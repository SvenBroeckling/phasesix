from django import forms

from apps.table.models import Table


class TableForm(forms.ModelForm):
    class Meta:
        model = Table
        fields = ("name",)
