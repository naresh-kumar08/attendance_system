from django.contrib import admin
from .models import FaceEmbedding


@admin.register(FaceEmbedding)
class FaceEmbeddingAdmin(admin.ModelAdmin):
    list_display = ("employee", "sample_index", "model_name", "quality_score", "is_active", "created_at")
    list_filter = ("is_active", "model_name")
    search_fields = ("employee__employee_id", "employee__full_name")
    readonly_fields = ("encrypted_embedding", "created_at", "updated_at")
