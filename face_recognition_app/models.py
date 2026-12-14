import json
import numpy as np
from cryptography.fernet import Fernet
from django.conf import settings
from django.db import models


def _get_fernet() -> Fernet:
    return Fernet(settings.BIOMETRIC_ENCRYPTION_KEY)


class FaceEmbedding(models.Model):
    """
    Encrypted biometric face embedding templates stored separately from
    ordinary employee profile data. Never exposed via public APIs.
    """

    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.CASCADE,
        related_name="face_embeddings",
    )
    encrypted_embedding = models.BinaryField()
    embedding_dim = models.PositiveIntegerField(default=128)
    model_name = models.CharField(max_length=64, default="SFace-2021dec")
    quality_score = models.FloatField(default=0.0)
    sample_index = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee", "sample_index"]
        indexes = [
            models.Index(fields=["employee", "is_active"]),
        ]

    @staticmethod
    def encrypt_vector(vector: np.ndarray) -> bytes:
        vec_list = [float(x) for x in np.asarray(vector, dtype=np.float32).flatten()]
        payload = json.dumps(vec_list).encode("utf-8")
        return _get_fernet().encrypt(payload)

    def decrypt_vector(self) -> np.ndarray:
        raw = _get_fernet().decrypt(bytes(self.encrypted_embedding))
        vec_list = json.loads(raw.decode("utf-8"))
        return np.asarray(vec_list, dtype=np.float32)

    def __str__(self) -> str:
        return f"BiometricTemplate<{self.employee.employee_id}#{self.sample_index}>"
