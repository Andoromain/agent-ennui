"""Modèles de données pour Agent qui s'ennuie"""
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class AgentType(str, Enum):
    CLAUDE_CODE = "claude-code"
    CODEX = "codex"
    GEMINI = "gemini"
    CUSTOM = "custom"


class BrowserConfig(BaseModel):
    headless: bool = False
    viewport_width: int = 1280
    viewport_height: int = 720
    slow_mo: int = 100  # ms
    record_video: bool = False
    video_dir: str = "./videos"
    user_agent: Optional[str] = None


class AgentConfig(BaseModel):
    type: AgentType
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    timeout: int = 120


class ScenarioConfig(BaseModel):
    type: str  # explorer, form_fuzzer, crud_tester, chaos
    weight: float = 1.0
    config: dict = Field(default_factory=dict)


# Protégés même sans fichier de configuration
DEFAULT_IGNORE_SELECTORS = [
    "a[href*='logout']",
    "a[href*='deconnexion']",
    "form[action*='logout']",
    "form[action*='deconnexion']",
    "[data-testid='production-only']",
    *(
        f"{tag}:contains('{text}')"
        for text in ("Payer", "Supprimer tout", "Déconnexion", "Logout")
        for tag in ("a", "button", "input", "[role='button']")
    ),
]


class SessionConfig(BaseModel):
    # Une faute de frappe ne doit pas désactiver une protection en silence
    model_config = ConfigDict(extra="forbid")

    duration_minutes: int = 10
    max_actions: int = 200
    crash_dir: str = "./crashes"
    screenshot_on_action: bool = False
    ignore_selectors: list[str] = Field(default_factory=lambda: list(DEFAULT_IGNORE_SELECTORS))
    allowed_hosts: list[str] = Field(default_factory=list)  # en plus de l'hôte de l'URL testée


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    agent: AgentConfig
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    session: SessionConfig = Field(default_factory=SessionConfig)
    scenarios: list[ScenarioConfig] = Field(default_factory=list)


class ActionType(str, Enum):
    NAVIGATE = "navigate"
    CLICK = "click"
    FILL = "fill"
    SELECT = "select"
    HOVER = "hover"
    SCROLL = "scroll"
    WAIT = "wait"
    REFRESH = "refresh"
    GO_BACK = "go_back"
    GO_FORWARD = "go_forward"


class ElementInfo(BaseModel):
    selector: str
    tag: str
    type: Optional[str] = None
    name: Optional[str] = None
    placeholder: Optional[str] = None
    text: Optional[str] = None
    is_visible: bool = True
    is_enabled: bool = True
    bbox: Optional[dict] = None  # x, y, width, height


class PageState(BaseModel):
    url: str
    title: str
    elements: list[ElementInfo] = Field(default_factory=list)
    forms: list[dict] = Field(default_factory=list)  # {selector, fields[]}
    links: list[dict] = Field(default_factory=list)   # {selector, href, text}
    buttons: list[dict] = Field(default_factory=list) # {selector, text, type}
    timestamp: datetime = Field(default_factory=datetime.now)
    screenshot_path: Optional[str] = None


class Action(BaseModel):
    type: ActionType
    selector: Optional[str] = None
    value: Optional[str] = None
    url: Optional[str] = None
    reasoning: str = ""  # Pourquoi l'agent a choisi cette action
    scenario: str = ""   # Quel scénario l'a générée


class ActionResult(BaseModel):
    action: Action
    success: bool
    error: Optional[str] = None
    new_state: Optional[PageState] = None
    screenshot_path: Optional[str] = None
    duration_ms: int
    timestamp: datetime = Field(default_factory=datetime.now)


class CrashInfo(BaseModel):
    type: Literal["error_500", "exception", "validation", "javascript_error", "network_error", "timeout"]
    url: str
    message: str
    stack_trace: Optional[str] = None
    screenshot_path: Optional[str] = None
    action_that_caused: Optional[Action] = None
    timestamp: datetime = Field(default_factory=datetime.now)
    severity: Literal["low", "medium", "high", "critical"] = "medium"


class SessionReport(BaseModel):
    start_time: datetime
    end_time: Optional[datetime] = None
    config: AppConfig
    total_actions: int = 0
    successful_actions: int = 0
    failed_actions: int = 0
    crashes: list[CrashInfo] = Field(default_factory=list)
    errors_500: int = 0
    exceptions: int = 0
    validations: int = 0
    javascript_errors: int = 0
    pages_visited: set[str] = Field(default_factory=set)
    unique_selectors_tested: set[str] = Field(default_factory=set)

    def add_crash(self, crash: CrashInfo):
        self.crashes.append(crash)
        if crash.type == "error_500":
            self.errors_500 += 1
        elif crash.type == "exception":
            self.exceptions += 1
        elif crash.type == "validation":
            self.validations += 1
        elif crash.type == "javascript_error":
            self.javascript_errors += 1

    def finalize(self):
        self.end_time = datetime.now()

    @property
    def duration_seconds(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return 0


class AgentResponse(BaseModel):
    success: bool
    content: str = ""
    error: Optional[str] = None
    duration_ms: int = 0