"""Built-in fallback configuration.

Only used when neither the live config nor the repo seed (`config/portfolio.json`)
exists. Three tiers: a public professional portfolio, an optional area opened
by answering questions, and one for invited people. The optional area ships
without questions, so it stays closed until the owner writes one; documents
without a tier are public.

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
)


def default_config() -> PortfolioConfig:
    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=True),
        branding=Branding(
            site_name=DEFAULT_SITE_NAME,
            tagline="A portfolio you can talk to.",
            intro=(
                "Ask about my work and experience. There's more to explore if "
                "you're curious."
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
                id="professional",
                name="Professional",
                subtitle="Work and experience",
                description="Roles, projects, skills, and results. Open to everyone.",
                order=1,
                access="public",
            ),
            Level(
                id="personal",
                name="Beyond work",
                subtitle="Explore more",
                description=(
                    "Interests, side projects, and the things not on a CV. "
                    "Optional: answer a question to open it."
                ),
                order=2,
                access="challenge",
                required_correct=1,
            ),
            Level(
                id="inner-circle",
                name="Inner circle",
                subtitle="By invitation",
                description="Shared with people I've invited.",
                order=3,
                access="invitation",
            ),
        ],
    )
