from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from job_profiles import JobProfile, get_profile, load_profiles


class JobProfileTestCase(unittest.TestCase):
    def test_starter_profiles_load_with_isolated_storage(self) -> None:
        root = Path(__file__).resolve().parents[1]

        profiles = load_profiles(root)

        self.assertEqual(
            set(profiles), {"software-engineering", "cad-design", "general-work"}
        )
        software_paths = profiles["software-engineering"].paths(root)
        cad_paths = profiles["cad-design"].paths(root)
        self.assertNotEqual(software_paths.database, cad_paths.database)
        self.assertIn("software-engineering", str(software_paths.apply_csv))
        self.assertIn("cad-design", str(cad_paths.apply_csv))

    def test_profiles_use_compact_search_hubs_for_wider_accepted_area(self) -> None:
        root = Path(__file__).resolve().parents[1]
        software = load_profiles(root)["software-engineering"]

        self.assertIn("Vancouver, WA", software.search_locations)
        self.assertIn("Tacoma, WA", software.search_locations)
        self.assertIn("Camas, WA", software.locations)
        self.assertIn("Olympia, WA", software.locations)
        self.assertLess(len(software.search_locations), len(software.locations))
        self.assertTrue(software.wellfound["enabled"])

    def test_software_engineering_is_the_default_profile(self) -> None:
        root = Path(__file__).resolve().parents[1]

        profile = get_profile(root)

        self.assertEqual(profile.slug, "software-engineering")

    def test_invalid_profile_policy_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            source = Path(tempdir) / "invalid.json"
            payload = {
                "slug": "invalid",
                "name": "Invalid",
                "description": "Invalid remote policy",
                "search_terms": ["Role"],
                "role_terms": ["role"],
                "remote_policy": "sometimes",
            }

            with self.assertRaisesRegex(ValueError, "remote_policy"):
                JobProfile.from_dict(json.loads(json.dumps(payload)), source)


if __name__ == "__main__":
    unittest.main()
