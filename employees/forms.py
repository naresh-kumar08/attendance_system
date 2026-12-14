from django import forms
from django.contrib.auth.password_validation import validate_password
from accounts.models import User
from departments.models import Department
from .models import Employee


class EmployeeCreateForm(forms.ModelForm):
    portal_username = forms.CharField(
        required=False,
        max_length=150,
        help_text="Leave blank to auto-use Employee ID (lowercase).",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Auto-generated if blank"}),
    )
    portal_password = forms.CharField(
        required=False,
        help_text="Leave blank to set default password 'Employee@123' (prompt employee to change).",
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Min 8 chars (optional)"}),
    )

    class Meta:
        model = Employee
        fields = [
            "full_name",
            "email",
            "phone_number",
            "department",
            "designation",
            "joining_date",
            "profile_photo",
            "account_status",
        ]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Full Name"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "name@company.com"}),
            "phone_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "+91 9876543210"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "designation": forms.TextInput(attrs={"class": "form-control", "placeholder": "Software Engineer"}),
            "joining_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "profile_photo": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "account_status": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)

    def clean_portal_username(self):
        uname = (self.cleaned_data.get("portal_username") or "").strip()
        if uname and User.objects.filter(username__iexact=uname).exists():
            raise forms.ValidationError("This username is already taken.")
        return uname

    def clean_portal_password(self):
        pwd = self.cleaned_data.get("portal_password") or ""
        if pwd:
            validate_password(pwd)
        return pwd


class EmployeeEditForm(forms.ModelForm):
    reset_password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Leave blank to keep unchanged"}),
    )

    class Meta:
        model = Employee
        fields = [
            "full_name",
            "email",
            "phone_number",
            "department",
            "designation",
            "joining_date",
            "profile_photo",
            "account_status",
        ]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "phone_number": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "designation": forms.TextInput(attrs={"class": "form-control"}),
            "joining_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "profile_photo": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "account_status": forms.Select(attrs={"class": "form-select"}),
        }

    def clean_reset_password(self):
        pwd = self.cleaned_data.get("reset_password") or ""
        if pwd:
            validate_password(pwd)
        return pwd
