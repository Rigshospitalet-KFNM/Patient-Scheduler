from django import forms

from infra.models import ScheduleClosure, TreatmentSpace


class TreatmentSpaceForm(forms.ModelForm):
    class Meta:
        model = TreatmentSpace
        fields = ["name", "location"]
        labels = {"name": "Room name", "location": "Location (optional)"}


class ScheduleClosureForm(forms.ModelForm):
    class Meta:
        model = ScheduleClosure
        fields = ["date", "space", "reason"]
        labels = {"space": "Treatment space"}
        widgets = {
            "date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["space"].empty_label = "All spaces"
        self.fields["space"].queryset = TreatmentSpace.objects.order_by("name", "pk")
        self.fields["space"].label_from_instance = lambda space: space.name
