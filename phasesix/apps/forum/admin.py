from django.contrib import admin
from unfold.admin import ModelAdmin

from apps.forum.models import Board, Post, Thread

admin.site.register(Board, ModelAdmin)
admin.site.register(Thread, ModelAdmin)
admin.site.register(Post, ModelAdmin)
