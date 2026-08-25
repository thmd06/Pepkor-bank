from django.db import models


class Branch(models.Model):
    """A physical PepkorBank branch."""

    name       = models.CharField(max_length=100)
    code       = models.CharField(max_length=10, unique=True)
    address    = models.TextField()
    city       = models.CharField(max_length=100)
    province   = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=10)
    phone      = models.CharField(max_length=20, blank=True)
    email      = models.EmailField(blank=True)

    # Geographic coordinates for map display
    latitude   = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude  = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )

    is_active  = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Branch"
        verbose_name_plural = "Branches"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class ATM(models.Model):
    """An ATM, optionally linked to a branch."""

    class ATMStatus(models.TextChoices):
        ONLINE      = "ONLINE",      "Online"
        OFFLINE     = "OFFLINE",     "Offline"
        MAINTENANCE = "MAINTENANCE", "Under Maintenance"
        OUT_OF_CASH = "OUT_OF_CASH", "Out of Cash"

    branch    = models.ForeignKey(
        Branch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="atms"
    )
    location_description = models.CharField(max_length=200)
    address    = models.TextField()
    latitude   = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude  = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    status     = models.CharField(
        max_length=15,
        choices=ATMStatus.choices,
        default=ATMStatus.ONLINE
    )
    last_serviced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "ATM"
        verbose_name_plural = "ATMs"

    def __str__(self):
        return f"ATM — {self.location_description}"
