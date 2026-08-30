from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Event, Reservation
from .serializers import EventSerializer, EventDetailSerializer, ReservationSerializer


class EventViewSet(viewsets.ModelViewSet):
    """
    /api/events/                         -> list, create
    /api/events/{id}/                    -> retrieve, update, partial_update, delete
    /api/events/upcoming/                -> [custom] list only upcoming events, soonest first
    /api/events/stats/                   -> [custom] platform-wide summary numbers
    /api/events/{id}/availability/       -> [custom] quick seat-availability check
    /api/events/{id}/reservations/       -> [custom] all reservations for one event
    /api/events/{id}/cancel_event/       -> [custom] cancel an event + auto-cancel its reservations
    """
    queryset = Event.objects.all()

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return EventDetailSerializer
        return EventSerializer

    def get_queryset(self):
        queryset = Event.objects.all()
        status_param = self.request.query_params.get('status')
        venue_param = self.request.query_params.get('venue')
        category_param = self.request.query_params.get('category')

        if status_param:
            queryset = queryset.filter(status=status_param)
        if venue_param:
            queryset = queryset.filter(venue__icontains=venue_param)
        if category_param:
            queryset = queryset.filter(category=category_param)

        return queryset

    @action(detail=False, methods=['get'])
    def upcoming(self, request):
        """Custom endpoint: GET /api/events/upcoming/
        Returns only events with status='upcoming' whose date is today or later."""
        queryset = Event.objects.filter(
            status='upcoming', date__gte=timezone.now().date()
        )
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Custom endpoint: GET /api/events/stats/
        Returns platform-wide numbers - handy for a dashboard or sanity check."""
        events = Event.objects.all()
        confirmed_reservations = Reservation.objects.filter(status='confirmed')

        total_seats = events.aggregate(total=Sum('total_seats'))['total'] or 0
        available_seats = events.aggregate(total=Sum('available_seats'))['total'] or 0

        data = {
            'total_events': events.count(),
            'upcoming_events': events.filter(status='upcoming').count(),
            'ongoing_events': events.filter(status='ongoing').count(),
            'completed_events': events.filter(status='completed').count(),
            'cancelled_events': events.filter(status='cancelled').count(),
            'total_seats_across_events': total_seats,
            'total_available_seats': available_seats,
            'total_seats_booked': total_seats - available_seats,
            'total_confirmed_reservations': confirmed_reservations.count(),
            'total_cancelled_reservations': Reservation.objects.filter(status='cancelled').count(),
        }
        return Response(data)

    @action(detail=True, methods=['get'])
    def availability(self, request, pk=None):
        """Custom endpoint: GET /api/events/{id}/availability/
        Lightweight endpoint a booking UI could poll before showing a seat picker."""
        event = self.get_object()
        data = {
            'event_id': event.id,
            'title': event.title,
            'total_seats': event.total_seats,
            'available_seats': event.available_seats,
            'seats_booked': event.total_seats - event.available_seats,
            'is_sold_out': event.available_seats == 0,
            'status': event.status,
        }
        return Response(data)

    @action(detail=True, methods=['get'])
    def reservations(self, request, pk=None):
        """Custom endpoint: GET /api/events/{id}/reservations/
        All reservations (any status) for a single event."""
        event = self.get_object()
        queryset = event.reservations.all()
        status_param = request.query_params.get('status')
        if status_param:
            queryset = queryset.filter(status=status_param)
        serializer = ReservationSerializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='cancel_event')
    def cancel_event(self, request, pk=None):
        """Custom endpoint: POST /api/events/{id}/cancel_event/
        Marks the event cancelled and auto-cancels every confirmed
        reservation tied to it (seats are not "restored" since the event
        itself is gone, but each reservation's status reflects reality)."""
        event = self.get_object()

        if event.status == 'cancelled':
            return Response({'error': 'Event is already cancelled.'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            event.status = 'cancelled'
            event.save()
            updated_count = event.reservations.filter(status='confirmed').update(status='cancelled')

        return Response({
            'message': f'Event "{event.title}" cancelled.',
            'reservations_auto_cancelled': updated_count,
            'event': EventSerializer(event).data,
        })


class ReservationViewSet(viewsets.ModelViewSet):
    """
    /api/reservations/                 -> list, create
    /api/reservations/{id}/            -> retrieve, update, partial_update
    /api/reservations/{id}/cancel/     -> restore seats + mark cancelled
    DELETE is intentionally disabled (see destroy() below) - cancelling
    keeps a record instead of destroying booking history.
    """
    serializer_class = ReservationSerializer

    def get_queryset(self):
        queryset = Reservation.objects.all()
        event_id = self.request.query_params.get('event_id')
        status_param = self.request.query_params.get('status')
        email_param = self.request.query_params.get('email')

        if event_id:
            queryset = queryset.filter(event_id=event_id)
        if status_param:
            queryset = queryset.filter(status=status_param)
        if email_param:
            queryset = queryset.filter(attendee_email__icontains=email_param)

        return queryset

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """POST /api/reservations/{id}/cancel/
        Restores the seats to the parent event and marks this reservation cancelled."""
        reservation = self.get_object()

        if reservation.status == 'cancelled':
            return Response({'error': 'Already cancelled.'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            event = Event.objects.select_for_update().get(pk=reservation.event_id)
            event.available_seats += reservation.seats_reserved
            event.save()

            reservation.status = 'cancelled'
            reservation.save()

        return Response(self.get_serializer(reservation).data)

    def destroy(self, request, *args, **kwargs):
        """Customization: hard-deleting a reservation would silently lose
        booking history and could desync seat counts, so we block it and
        point the client at the cancel action instead."""
        return Response(
            {'error': 'Reservations cannot be deleted. Use POST /api/reservations/{id}/cancel/ instead.'},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )
