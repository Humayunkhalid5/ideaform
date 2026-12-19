"""Import every model so ``Base.metadata`` is complete for Alembic."""

from app.models.admin import (
    AdminInvite,
    AdminRecoveryCode,
    AdminSession,
    AdminUser,
    AdminUserRole,
    Permission,
    Role,
    RolePermission,
)
from app.models.agent import AgentRun, LLMCache, ProjectArtifact
from app.models.audit import AuditLog
from app.models.billing import Plan, Subscription, UsageDaily
from app.models.evaluation import (
    Competitor,
    Evaluation,
    EvaluationDimension,
    EvaluationEvidence,
)
from app.models.project import (
    Project,
    ProjectFeedback,
    ProjectRequirement,
    ProjectVersion,
)
from app.models.platform import Announcement, DataRequest, PlatformSetting, UserNote
from app.models.research import Embedding, ResearchChunk, ResearchSource
from app.models.scrape import CrawlPage, ScrapeJob
from app.models.search import SearchCache, SearchUsage
from app.models.support import CannedResponse, SupportTicket, TicketMessage
from app.models.user import User

__all__ = [
    "AdminInvite",
    "AdminRecoveryCode",
    "AdminSession",
    "AdminUser",
    "AdminUserRole",
    "Permission",
    "Role",
    "RolePermission",
    "AuditLog",
    "Plan",
    "Subscription",
    "UsageDaily",
    "Announcement",
    "DataRequest",
    "PlatformSetting",
    "UserNote",
    "CannedResponse",
    "SupportTicket",
    "TicketMessage",
    "AgentRun",
    "Competitor",
    "CrawlPage",
    "Embedding",
    "Evaluation",
    "LLMCache",
    "EvaluationDimension",
    "EvaluationEvidence",
    "Project",
    "ProjectArtifact",
    "ProjectFeedback",
    "ProjectRequirement",
    "ProjectVersion",
    "ResearchChunk",
    "ResearchSource",
    "ScrapeJob",
    "SearchCache",
    "SearchUsage",
    "User",
]
