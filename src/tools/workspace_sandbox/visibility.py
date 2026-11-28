"""Exact reviewed CUDA selector; device mounts and runtime checks remain separate."""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

from core.subprocess_env import CUDA_VISIBLE_DEVICES_ENV_VAR


class CudaVisibility(BaseModel):
    """A present binding distinguishes unset from an explicit empty selector."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)

    cuda_visible_devices: str | None = Field(pattern=r"^[^\x00]*$")

    def apply(self, environment: Mapping[str, str]) -> dict[str, str]:
        result = dict(environment)
        result.pop(CUDA_VISIBLE_DEVICES_ENV_VAR, None)
        if self.cuda_visible_devices is not None:
            result[CUDA_VISIBLE_DEVICES_ENV_VAR] = self.cuda_visible_devices
        return result
