"""Built-in fallback configuration.

Only used when neither the live config nor the repo seed (`config/portfolio.json`)
exists. Levels are named but ship without questions, so a fresh clone is fully
browsable — gating switches on as soon as the owner authors questions.

Nothing here names a person or a product: the site is "My Portfolio" and the
owner is blank until someone fills them in.
"""

from __future__ import annotations

from app.portfolio.models import (
    DEFAULT_SITE_NAME,
    Branding,
    Footer,
    Level,
    Owner,
    PortfolioConfig,
    PortfolioSettings,
    UnlockRule,
)


def default_config() -> PortfolioConfig:
    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=True),
        branding=Branding(
            site_name=DEFAULT_SITE_NAME,
            tagline="A portfolio you can talk to, and unlock.",
            intro=(
                "Ask questions to discover what's here. Answer a few along the "
                "way and deeper layers open up."
            ),
            welcome_message="Ask me anything about what I've built.",
            suggested_questions=[
                "What should I know about you first?",
                "What have you built recently?",
                "What are you best at?",
            ],
            theme="editorial",
        ),
        owner=Owner(),
        footer=Footer(
            show=True,
            tagline="Ask questions. Explore the work.",
            contacts=[],
        ),
        levels=[
            Level(
                id="surface",
                name="The Surface",
                subtitle="Introduction",
                description="Who this is and what they do.",
                order=1,
                visibility="public",
                unlock=UnlockRule(type="always"),
            ),
            Level(
                id="work",
                name="The Work",
                subtitle="Experience",
                description="Roles, responsibilities, and results.",
                order=2,
                unlock=UnlockRule(
                    type="challenges", level_id="surface", required_correct=2
                ),
            ),
            Level(
                id="craft",
                name="The Craft",
                subtitle="Technical depth",
                description="Architecture, decisions, and trade-offs.",
                order=3,
                unlock=UnlockRule(
                    type="challenges", level_id="work", required_correct=2
                ),
            ),
            Level(
                id="backstage",
                name="Behind the Scenes",
                subtitle="Hidden",
                description="Philosophy, side quests, and the things not on a CV.",
                order=4,
                unlock=UnlockRule(type="previous_level", level_id="craft"),
            ),
        ],
    )
