from django import forms
from .models import Department


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ["name", "code", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Engineering"}),
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. ENG"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Department overview..."}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()
