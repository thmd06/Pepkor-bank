from django.contrib import admin

from .models import ATM, Branch


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display  = ("name", "code", "city", "province", "phone", "is_active")
    list_filter   = ("province", "is_active")
    search_fields = ("name", "code", "city", "address")
    ordering      = ("name",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(ATM)
class ATMAdmin(admin.ModelAdmin):
    list_display  = ("location_description", "branch", "status", "last_serviced_at")
    list_filter   = ("status", "branch")
    search_fields = ("location_description", "address")
    readonly_fields = ("created_at", "updated_at")
