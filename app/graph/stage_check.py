from typing import Literal

from app.core.config import Settings, get_settings
from app.graph.drafting_state import DRAFTING_STAGE_OUTPUTS, DraftState
from app.tools.draft_workspace import DraftWorkspaceTool


StageRoute = Literal["retry", "continue", "degrade"]


class StageCheck:
    """drafting graph 阶段产物审查器。"""

    def __init__(self, settings: Settings | None = None) -> None:
        """初始化阶段审查器。

        Args:
            settings: 应用配置,未传入时读取全局配置。

        Returns:
            无返回值。
        """
        self.settings = settings or get_settings()

    def check(self, state: DraftState, stage: str) -> DraftState:
        """检查指定阶段 artifact 是否存在且非空。

        Args:
            state: 当前 graph state。
            stage: 待检查阶段名。

        Returns:
            写入重试、降级和 trace 信息后的 state。
        """
        artifact_key = DRAFTING_STAGE_OUTPUTS[stage]
        observation = DraftWorkspaceTool(self.settings, project_id=state["project_id"]).run(
            {"action": "read", "artifact_key": artifact_key}
        )
        content = "" if observation.error or not observation.evidence else str(observation.evidence[0].get("content") or "")
        if content.strip():
            return self._copy_state(state, artifacts={**state["artifacts"], stage: artifact_key})

        retries = dict(state["stage_retries"])
        current_retry = retries.get(stage, 0)
        events = list(state["trace_events"])
        if current_retry < self.settings.graph_stage_max_retries:
            retries[stage] = current_retry + 1
            events.append(
                {
                    "event": "stage_retry",
                    "data": {"stage": stage, "artifact_key": artifact_key, "retry": retries[stage]},
                }
            )
            artifacts = dict(state["artifacts"])
            artifacts.pop(stage, None)
            return self._copy_state(state, artifacts=artifacts, stage_retries=retries, trace_events=events)

        events.append(
            {
                "event": "drafting_degraded",
                "data": {"stage": stage, "artifact_key": artifact_key, "completed_stages": list(state["artifacts"])},
            }
        )
        return self._copy_state(
            state,
            artifacts={**state["artifacts"], stage: artifact_key},
            stage_retries=retries,
            drafting_incomplete=True,
            failed_stage=stage,
            trace_events=events,
        )

    def route(self, state: DraftState, stage: str) -> StageRoute:
        """根据审查结果选择继续、重试或降级出口。"""
        if state.get("failed_stage") == stage:
            return "degrade"
        if state["stage_retries"].get(stage, 0) > 0 and stage not in state["artifacts"]:
            return "retry"
        return "continue"

    def _copy_state(self, state: DraftState, **updates) -> DraftState:
        """复制 graph state 并应用更新。"""
        next_state: DraftState = {
            "project_id": state["project_id"],
            "artifacts": dict(state["artifacts"]),
            "stage_retries": dict(state["stage_retries"]),
            "drafting_incomplete": state["drafting_incomplete"],
            "trace_thread_id": state["trace_thread_id"],
            "failed_stage": state.get("failed_stage"),
            "trace_events": list(state["trace_events"]),
        }
        next_state.update(updates)
        return next_state
