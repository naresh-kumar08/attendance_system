from django import forms
from employees.models import Employee
from .models import Attendance, AttendanceSettings, Holiday, Leave


class ManualAttendanceForm(forms.Form):
    employee = forms.ModelChoiceField(
        queryset=Employee.objects.filter(account_status=Employee.AccountStatus.ACTIVE).order_by("full_name"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    date = forms.DateField(
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    check_in_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
    )
    check_out_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
    )
    status = forms.ChoiceField(
        choices=Attendance.Status.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    remarks = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Reason for manual entry/edit..."}),
    )

    def clean(self):
        cleaned = super().clean()
        ci = cleaned.get("check_in_time")
        co = cleaned.get("check_out_time")
        if co and not ci:
            self.add_error("check_in_time", "Check-in time is required when check-out time is specified.")
        if ci and co and co < ci:
            self.add_error("check_out_time", "Check-out time cannot be earlier than check-in time.")
        return cleaned


class AttendanceEditForm(forms.Form):
    check_in_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
    )
    check_out_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
    )
    status = forms.ChoiceField(
        choices=Attendance.Status.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    remarks = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Audit reason for modification (required)..."}),
    )

    def clean(self):
        cleaned = super().clean()
        ci = cleaned.get("check_in_time")
        co = cleaned.get("check_out_time")
        if co and not ci:
            self.add_error("check_in_time", "Check-in time is required when check-out time is specified.")
        if ci and co and co < ci:
            self.add_error("check_out_time", "Check-out time cannot be earlier than check-in time.")
        return cleaned


WEEKDAY_CHOICES = [
    ("0", "Monday"),
    ("1", "Tuesday"),
    ("2", "Wednesday"),
    ("3", "Thursday"),
    ("4", "Friday"),
    ("5", "Saturday"),
    ("6", "Sunday"),
]


class AttendanceSettingsForm(forms.ModelForm):
    weekly_off_days = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = AttendanceSettings
        fields = [
            "company_name",
            "office_start_time",
            "office_end_time",
            "grace_period_minutes",
            "half_day_threshold_hours",
            "full_day_threshold_hours",
            "overtime_threshold_hours",
            "face_match_threshold",
            "liveness_min_score",
            "require_liveness_challenge",
        ]
        widgets = {
            "company_name": forms.TextInput(attrs={"class": "form-control"}),
            "office_start_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "office_end_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "grace_period_minutes": forms.NumberInput(attrs={"class": "form-control", "min": 0, "max": 180}),
            "half_day_threshold_hours": forms.NumberInput(attrs={"class": "form-control", "step": "0.5", "min": 1, "max": 8}),
            "full_day_threshold_hours": forms.NumberInput(attrs={"class": "form-control", "step": "0.5", "min": 2, "max": 16}),
            "overtime_threshold_hours": forms.NumberInput(attrs={"class": "form-control", "step": "0.5", "min": 4, "max": 18}),
            "face_match_threshold": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.25", "max": "0.85"}),
            "liveness_min_score": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.10", "max": "0.95"}),
            "require_liveness_challenge": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and isinstance(self.instance.weekly_off_days, list):
            self.fields["weekly_off_days"].initial = [str(d) for d in self.instance.weekly_off_days]

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.weekly_off_days = [int(d) for d in self.cleaned_data.get("weekly_off_days", [])]
        if commit:
            obj.save()
        return obj


class HolidayForm(forms.ModelForm):
    class Meta:
        model = Holiday
        fields = ["name", "date", "holiday_type", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Republic Day"}),
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "holiday_type": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class LeaveRequestForm(forms.ModelForm):
    class Meta:
        model = Leave
        fields = ["start_date", "end_date", "leave_type", "reason"]
        widgets = {
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "end_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "leave_type": forms.Select(attrs={"class": "form-select"}),
            "reason": forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Reason for leave or WFH..."}),
        }

    def clean(self):
        cleaned = super().clean()
        s = cleaned.get("start_date")
        e = cleaned.get("end_date")
        if s and e and e < s:
            self.add_error("end_date", "End date cannot be before start date.")
        return cleaned
