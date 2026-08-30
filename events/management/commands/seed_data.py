from datetime import date, timedelta

from django.core.management.base import BaseCommand

from events.models import Event


class Command(BaseCommand):
    help = 'Seeds the database with a handful of sample events for quick manual/Postman testing.'

    def handle(self, *args, **options):
        sample_events = [
            {
                'title': 'PyCon India 2026', 'venue': 'NIMHANS Convention Centre, Bangalore',
                'date': date.today() + timedelta(days=30), 'category': 'conference',
                'price': 1500, 'total_seats': 500, 'available_seats': 500, 'status': 'upcoming',
            },
            {
                'title': 'Arijit Singh Live', 'venue': 'DY Patil Stadium, Mumbai',
                'date': date.today() + timedelta(days=45), 'category': 'concert',
                'price': 3500, 'total_seats': 1000, 'available_seats': 3, 'status': 'upcoming',
            },
            {
                'title': 'Django REST Framework Workshop', 'venue': 'WeWork, Bengaluru',
                'date': date.today() + timedelta(days=10), 'category': 'workshop',
                'price': 999, 'total_seats': 30, 'available_seats': 30, 'status': 'upcoming',
            },
            {
                'title': 'City Marathon 2026', 'venue': 'Marine Drive, Chennai',
                'date': date.today() - timedelta(days=5), 'category': 'sports',
                'price': 500, 'total_seats': 2000, 'available_seats': 0, 'status': 'completed',
            },
            {
                'title': 'Startup Founders Meetup', 'venue': 'T-Hub, Hyderabad',
                'date': date.today() + timedelta(days=90), 'category': 'meetup',
                'price': 0, 'total_seats': 60, 'available_seats': 60, 'status': 'cancelled',
            },
        ]

        created = 0
        for data in sample_events:
            _, was_created = Event.objects.get_or_create(title=data['title'], defaults=data)
            if was_created:
                created += 1

        self.stdout.write(self.style.SUCCESS(
            f'Done. Created {created} new event(s) (skipped any that already existed).'
        ))
