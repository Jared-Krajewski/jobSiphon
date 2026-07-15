from __future__ import annotations

import unittest
import tempfile
from pathlib import Path

from job_profiles import load_profiles
from jobs_core import Job, init_db, update_seen
from main import (
    is_target_location,
    prefilter,
    requires_too_much_experience,
    role_signal_score,
)


class ProfilePipelineTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parents[1]
        cls.profiles = load_profiles(root)

    def job(self, title: str, location: str, description: str) -> Job:
        return Job(
            title=title,
            company="Example Company",
            url=f"https://example.com/{title.lower().replace(' ', '-')}",
            description=description,
            location=location,
            date_posted="2026-07-15",
            employment_type="Full-time",
            source="indeed",
        )

    def test_general_work_is_not_judged_as_software(self) -> None:
        job = self.job(
            "Warehouse Associate",
            "Portland, OR",
            "Full-time warehouse role with training provided and a safety focus.",
        )

        general = prefilter([job], set(), self.profiles["general-work"])
        software = prefilter([job], set(), self.profiles["software-engineering"])

        self.assertEqual(general, [job])
        self.assertEqual(software, [])

    def test_cad_role_uses_cad_profile_signals(self) -> None:
        job = self.job(
            "AutoCAD Drafter",
            "Beaverton, OR",
            "Create shop drawings and construction documents using AutoCAD.",
        )

        cad_score = role_signal_score(job, self.profiles["cad-design"])
        software_score = role_signal_score(job, self.profiles["software-engineering"])

        self.assertGreaterEqual(cad_score, 8)
        self.assertEqual(software_score, 0)
        self.assertTrue(is_target_location(job, self.profiles["cad-design"]))

    def test_nearby_portland_and_puget_sound_cities_are_accepted(self) -> None:
        profile = self.profiles["general-work"]

        for city in ("Vancouver, WA", "Camas, WA", "Salem, OR", "Tacoma, WA"):
            with self.subTest(city=city):
                job = self.job(
                    "Field Service Technician",
                    city,
                    "Full-time field service work with training provided.",
                )
                self.assertTrue(is_target_location(job, profile))

        too_far = self.job(
            "Field Service Technician",
            "Eugene, OR",
            "Full-time field service work with training provided.",
        )
        self.assertFalse(is_target_location(too_far, profile))

        for wrong_region in ("Portland, ME", "Vancouver, BC", "Kentucky"):
            with self.subTest(wrong_region=wrong_region):
                wrong = self.job(
                    "Field Service Technician",
                    wrong_region,
                    "Full-time field service work with training provided.",
                )
                self.assertFalse(is_target_location(wrong, profile))

    def test_experience_limit_is_profile_configurable(self) -> None:
        description = "Requires 5+ years of professional drafting experience."

        self.assertTrue(requires_too_much_experience(description, 3))
        self.assertFalse(requires_too_much_experience(description, 5))
        self.assertFalse(requires_too_much_experience(description, None))

    def test_us_only_remote_profile_rejects_unspecified_global_listing(self) -> None:
        job = self.job(
            "Software Engineer",
            "Remote",
            "Join our distributed product engineering team.",
        )
        job.source = "remoteok"

        self.assertFalse(is_target_location(job, self.profiles["software-engineering"]))

    def test_seen_job_update_refreshes_existing_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            database = Path(tempdir) / "seen.db"
            conn = init_db(database)
            conn.execute(
                "INSERT INTO seen_jobs (url, evaluated_at) VALUES (?, ?)",
                ("https://example.com/job", "2020-01-01"),
            )
            conn.commit()

            update_seen(conn, ["https://example.com/job"])
            refreshed = conn.execute(
                "SELECT evaluated_at FROM seen_jobs WHERE url = ?",
                ("https://example.com/job",),
            ).fetchone()[0]
            conn.close()

        self.assertNotEqual(refreshed, "2020-01-01")


if __name__ == "__main__":
    unittest.main()
