"""Locust baseline load test for Vachaspati AI FastAPI control plane."""

from __future__ import annotations

from locust import HttpUser, between, task


class ControlPlaneUser(HttpUser):
    wait_time = between(0.1, 0.4)

    @task(5)
    def health_live(self) -> None:
        self.client.get("/health/live", name="/health/live")

    @task(3)
    def public_catalog(self) -> None:
        self.client.get("/api/public/catalog", name="/api/public/catalog")

    @task(2)
    def public_announcements(self) -> None:
        self.client.get("/api/public/announcements", name="/api/public/announcements")

    @task(2)
    def billing_packages(self) -> None:
        self.client.get("/api/billing/packages", name="/api/billing/packages")

    @task(1)
    def auth_me_unauth(self) -> None:
        self.client.get("/api/auth/me", name="/api/auth/me")
