from time import sleep

from django.core.management.base import BaseCommand

from users.dating import advance_deadlines


from users.dating_game_api import advance_game


class Command(BaseCommand):
    help = 'Close dating rounds and expire pending offers or venue requests.'

    def add_arguments(self, parser):
        parser.add_argument('--watch', action='store_true', help='Poll for deadlines every five seconds.')

    def handle(self, *args, **options):
        advance_deadlines()
        advance_game()
        if options['watch']:
            try:
                while True:
                    sleep(5)
                    advance_deadlines()
                    advance_game()
            except KeyboardInterrupt:
                return
