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

    def test_board_toolbar_subscribes_to_the_board(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("forum:board_detail", args=[self.board.pk]))

        self.assertContains(
            response, reverse("forum:subscribe", kwargs={"mode": "board"})
        )
        self.assertContains(response, 'aria-current="page"')


class ForumSubscriptionTests(TestCase):
    def setUp(self):
        self.reader = User.objects.create_user("reader", email="reader@example.com")
        self.staff = User.objects.create_user(
            "staff", email="staff@example.com", is_staff=True
        )
        self.staff_board = Board.objects.create(name="Staff room", is_staff_only=True)
        self.staff_thread = Thread.objects.create(
            board=self.staff_board, name="Secret", created_by=self.staff
        )
        self.board = Board.objects.create(name="General")
        self.thread = Thread.objects.create(
            board=self.board, name="Hello", created_by=self.reader
        )

    def subscribe(self, mode, obj, value="true"):
        return self.client.post(
            reverse("forum:subscribe", kwargs={"mode": mode}),
            {"object": obj.pk, "value": value},
        )

    def test_only_staff_may_subscribe_to_a_staff_only_board_or_its_threads(self):
        for user, mode, obj, status in [
            (None, "thread", self.thread, 403),
            (self.reader, "board", self.staff_board, 403),
            (self.reader, "thread", self.staff_thread, 403),
            (self.reader, "thread", self.thread, 200),
            (self.staff, "board", self.staff_board, 200),
            (self.staff, "thread", self.staff_thread, 200),
        ]:
            with self.subTest(user=user, mode=mode, obj=obj.name):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.subscribe(mode, obj).status_code, status)

        self.assertFalse(self.reader.boardsubscription_set.exists())
        self.assertEqual(
            list(self.reader.threadsubscription_set.values_list("thread", flat=True)),
            [self.thread.pk],
        )

    def test_subscribing_twice_keeps_one_subscription_and_unsubscribing_works(self):
        self.client.force_login(self.reader)

        self.subscribe("thread", self.thread)
        self.subscribe("thread", self.thread)
        self.assertEqual(self.reader.threadsubscription_set.count(), 1)

        self.subscribe("thread", self.thread, value="false")
        self.assertFalse(self.reader.threadsubscription_set.exists())

    def test_staff_only_posts_are_mailed_to_active_staff_subscribers_only(self):
        former = User.objects.create_user(
            "former", email="former@example.com", is_staff=True, is_active=False
        )
        for user in (self.reader, self.staff, former):
            user.boardsubscription_set.create(board=self.staff_board)
            user.threadsubscription_set.create(thread=self.thread)

        self.assertEqual(self.staff_thread.subscriber_emails(), {"staff@example.com"})
        self.assertEqual(
            self.thread.subscriber_emails(),
            {"reader@example.com", "staff@example.com"},
        )
