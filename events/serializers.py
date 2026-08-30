from rest_framework import serializers

from .models import Event, Reservation


class EventSerializer(serializers.ModelSerializer):
    """
    Serializer used for list/create/update of events.
    `reservations_count` is a computed (read-only) field showing how many
    confirmed reservations exist for the event.
    """
    reservations_count = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = [
            'id', 'title', 'venue', 'date', 'category', 'price',
            'total_seats', 'available_seats', 'status',
            'created_at', 'updated_at', 'reservations_count',
        ]

    def get_reservations_count(self, obj):
        return obj.reservations.filter(status='confirmed').count()

    def validate(self, data):
        # On PATCH, fields not sent won't be in `data`, so fall back to the
        # existing instance value where relevant.
        total_seats = data.get('total_seats', getattr(self.instance, 'total_seats', None))
        available_seats = data.get('available_seats', getattr(self.instance, 'available_seats', None))

        if total_seats is not None and available_seats is not None:
            if available_seats > total_seats:
                raise serializers.ValidationError(
                    {'available_seats': 'available_seats cannot exceed total_seats.'}
                )
        return data


class EventDetailSerializer(EventSerializer):
    """
    Customization: a richer serializer used only for the retrieve (single
    event) view, additionally nesting the event's confirmed reservations so
    a client can see who has booked without a second request.
    """
    reservations = serializers.SerializerMethodField()

    class Meta(EventSerializer.Meta):
        fields = EventSerializer.Meta.fields + ['reservations']

    def get_reservations(self, obj):
        qs = obj.reservations.filter(status='confirmed')
        return ReservationSerializer(qs, many=True).data


class ReservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reservation
        fields = [
            'id', 'event', 'attendee_name', 'attendee_email',
            'seats_reserved', 'notes', 'status', 'created_at', 'updated_at',
        ]
        read_only_fields = ['status', 'created_at', 'updated_at']

    def validate_seats_reserved(self, value):
        if value < 1:
            raise serializers.ValidationError('Must reserve at least 1 seat.')
        return value

    def validate_attendee_email(self, value):
        return value.strip().lower()

    def validate(self, data):
        event = data.get('event', getattr(self.instance, 'event', None))

        if event.status not in ('upcoming', 'ongoing'):
            raise serializers.ValidationError(
                f'Cannot reserve seats for a {event.status} event.'
            )

        requested_seats = data.get('seats_reserved')

        if requested_seats is not None:
            if self.instance is None:
                # Creating a brand new reservation.
                if requested_seats > event.available_seats:
                    raise serializers.ValidationError(
                        f'Only {event.available_seats} seat(s) available.'
                    )
            else:
                # Updating an existing (still-confirmed) reservation - only the
                # *difference* in seats needs to be available.
                seat_difference = requested_seats - self.instance.seats_reserved
                if seat_difference > 0 and seat_difference > event.available_seats:
                    raise serializers.ValidationError(
                        f'Only {event.available_seats} additional seat(s) available.'
                    )

        return data

    def create(self, validated_data):
        from django.db import transaction

        event = validated_data['event']
        seats_requested = validated_data['seats_reserved']

        # --- Customization / improvement over the brief's minimal version:
        # select_for_update() locks the Event row for the duration of the
        # transaction so two simultaneous requests can't both read the same
        # available_seats value and overbook the last seat. This directly
        # addresses the "two users booking the last seat" scenario called
        # out in the brief's context section. ---
        with transaction.atomic():
            locked_event = Event.objects.select_for_update().get(pk=event.pk)
            if seats_requested > locked_event.available_seats:
                raise serializers.ValidationError(
                    f'Only {locked_event.available_seats} seat(s) available.'
                )
            locked_event.available_seats -= seats_requested
            locked_event.save()
            reservation = Reservation.objects.create(**validated_data)

        return reservation

    def update(self, instance, validated_data):
        from django.db import transaction

        new_seats = validated_data.get('seats_reserved', instance.seats_reserved)
        new_notes = validated_data.get('notes', instance.notes)
        new_name = validated_data.get('attendee_name', instance.attendee_name)
        new_email = validated_data.get('attendee_email', instance.attendee_email)

        with transaction.atomic():
            locked_event = Event.objects.select_for_update().get(pk=instance.event_id)
            seat_difference = new_seats - instance.seats_reserved

            if seat_difference > locked_event.available_seats:
                raise serializers.ValidationError(
                    f'Only {locked_event.available_seats} additional seat(s) available.'
                )

            locked_event.available_seats -= seat_difference
            locked_event.save()

            instance.seats_reserved = new_seats
            instance.notes = new_notes
            instance.attendee_name = new_name
            instance.attendee_email = new_email
            instance.save()

        return instance
