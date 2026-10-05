from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.forum.models import Board, Post, Thread


class ForumToolbarTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("reader")
        self.board = Board.objects.create(name="General")
        self.staff_board = Board.objects.create(name="Staff room", is_staff_only=True)
        self.thread = Thread.objects.create(
            board=self.board, name="Hello", created_by=self.user
        )
        Post.objects.create(thread=self.thread, text="First", created_by=self.user)

    def test_thread_tabs_hide_staff_only_boards_from_players(self):
        self.client.force_login(self.user)

        response = self.client.get(self.thread.get_absolute_url())

        self.assertContains(
            response, reverse("forum:board_detail", args=[self.board.pk])
        )
        self.assertNotContains(
            response, reverse("forum:board_detail", args=[self.staff_board.pk])
        )

    def test_thread_toolbar_subscribes_to_the_thread(self):
        self.client.force_login(self.user)

        response = self.client.get(self.thread.get_absolute_url())

        self.assertContains(
            response, reverse("forum:subscribe", kwargs={"mode": "thread"})
        )
        self.assertContains(response, "fa-reply")

    def test_board_toolbar_subscribes_to_the_board(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("forum:board_detail", args=[self.board.pk]))

        self.assertContains(
            response, reverse("forum:subscribe", kwargs={"mode": "board"})
        )
        self.assertContains(response, 'aria-current="page"')
