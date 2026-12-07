from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from ruamel.yaml import YAML

from sutramotion.models.base import Strict

DeviceUUID = r"^GPU-[0-9A-Fa-f]{16}$"
VISIBILITY = {"ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES", "GPU_DEVICE_ORDINAL"}
Role = Literal["tts", "align", "lipsync", "voice_training", "broll", "drafter", "critic", "video_youtube", "video_reel"]
CPU_FALLBACK_ROLES = {"tts", "align", "video_youtube", "video_reel"}


class Card(Strict):
    uuid: str = Field(pattern=DeviceUUID)
    name_hint: str
    vram_gb_hint: int = Field(gt=0)
    windows_pci_bus: str | None = Field(default=None, pattern=r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")

    @property
    def identifier(self) -> str:
        return "GPU-" + self.uuid[4:].lower()


class Assignment(Strict):
    card: str
    fallback: Literal["cpu", "skip"]
    max_vram_pct: int = Field(default=80, ge=10, le=100)
    idle_release_s: int = Field(default=30, ge=0)


class LlmServer(Strict):
    mode: Literal["managed", "external"] = "external"
    binary: Path | None = None
    model_path: Path | None = None
    port: int = Field(default=8091, ge=1, le=65535)
    extra_args: list[str] = []
    external_base_url: str = "http://127.0.0.1:1234/v1"


class GpuConfig(Strict):
    enabled: bool = False
    cards: dict[str, Card]
    roles: dict[Role, Assignment]
    training_claim_file: Path
    legacy_training_lock: Path
    lease_dir: Path = Path("data/gpu-leases")
    thermal_pause_c: float = Field(default=85, ge=30, le=110)
    poll_seconds: int = Field(default=10, ge=1, le=60)
    concurrent_lanes_allowed: bool = False
    external_vram_mb_threshold: int = Field(default=512, ge=0)
    llm_server: LlmServer = LlmServer()
    env: dict[str, str] = {}

    @model_validator(mode="after")
    def validate_assignments(self):
        if VISIBILITY.intersection(self.env):
            raise ValueError("the scheduler controls device visibility")
        if len({card.identifier for card in self.cards.values()}) != len(self.cards):
            raise ValueError("card UUIDs must be unique")
        if any(assignment.card not in self.cards for assignment in self.roles.values()):
            raise ValueError("all role assignments must reference a configured card")
        for role in ("video_youtube", "video_reel"):
            if role in self.roles and self.roles[role].fallback != "cpu":
                raise ValueError("video encoding requires a CPU fallback")
        return self


def load_config(root: Path) -> GpuConfig:
    doc = YAML(typ="safe").load(root / "config/gpu.yaml")
    config = GpuConfig.model_validate(doc)
    return config.model_copy(update={"lease_dir": root / config.lease_dir})
