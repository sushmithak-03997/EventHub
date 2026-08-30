from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework import status

from .models import Event, Reservation


class ReservationFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.event = Event.objects.create(
            title='Test Conf', venue='Test Hall', date='2026-12-01',
            total_seats=2, available_seats=2, status='upcoming',
        )

    def test_reservation_deducts_seats(self):
        response = self.client.post('/api/reservations/', {
            'event': self.event.id,
            'attendee_name': 'Alice',
            'attendee_email': 'alice@example.com',
            'seats_reserved': 2,
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 0)

    def test_overbooking_returns_400(self):
        response = self.client.post('/api/reservations/', {
            'event': self.event.id,
            'attendee_name': 'Bob',
            'attendee_email': 'bob@example.com',
            'seats_reserved': 5,
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cancel_restores_seats(self):
        create = self.client.post('/api/reservations/', {
            'event': self.event.id,
            'attendee_name': 'Carol',
            'attendee_email': 'carol@example.com',
            'seats_reserved': 1,
        })
        reservation_id = create.data['id']
        response = self.client.post(f'/api/reservations/{reservation_id}/cancel/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 2)
