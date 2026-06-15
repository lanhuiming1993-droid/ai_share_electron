from __future__ import annotations

from pathlib import Path
import unittest

import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
SERENITY_SKILL_DIR = REPO_ROOT / "deploy" / "hermes" / "serenity-skill"


class SerenitySkillTests(unittest.TestCase):
    def test_serenity_skill_is_installed_with_hermes_boundary(self) -> None:
        skill_text = (SERENITY_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")

        self.assertIn("Optional supply-chain bottleneck research framework", skill_text)
        self.assertIn("It is an analysis framework, not a source and not an automatic router.", skill_text)
        self.assertIn("Do not hijack generic stock questions", skill_text)
        self.assertIn("serenity-skill：供应链瓶颈分析框架，不作为事实信源", skill_text)

    def test_serenity_skill_disables_implicit_invocation_for_hermes(self) -> None:
        config = yaml.safe_load((SERENITY_SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8"))

        self.assertIs(config["policy"]["allow_implicit_invocation"], False)

    def test_serenity_scorecard_script_is_bundled(self) -> None:
        script = SERENITY_SKILL_DIR / "scripts" / "serenity_scorecard.py"

        self.assertTrue(script.exists())
        self.assertIn("def score", script.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
