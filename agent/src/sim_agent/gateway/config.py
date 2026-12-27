"""Gateway settings from the environment, described in `DOCUMENTATION.md`."""

import os
from dataclasses import dataclass
from pathlib import Path

from ..config import DEFAULT_BACKEND_URL

# Semantic Treehouse's tools that agents may call, without the `sth_` prefix, chosen for what the
# missions need: who am I, finding and reading specifications, mappings, issues, ontologies and
# code lists; and, on an STH build that has them, creating message models (from LinkML), code
# lists and mappings, and opening and commenting on issues. A write tool needs the read tools that
# supply its ids: a mapping needs the source and target version ids from the specification tools.
# STH_TOOLS replaces this list.
DEFAULT_STH_TOOLS = (
    "get_my_account",
    "list_projects",
    "list_specifications",
    "search_specifications",
    "get_specification",
    "get_spec_version",
    "search_elements",
    "get_element",
    "get_message_model_tree",
    "get_message_model_diff_tree",
    "get_mapping",
    "get_mapping_version",
    "get_mapping_version_sssom",
    "list_issues",
    "get_issue",
    "list_ontology_classes",
    "list_discussion_posts",
    "get_ontology_class",
    "get_codelist_version",
    "list_codelist_entries",
    "list_groups",
    "get_group",
    "list_group_members",
    "get_meeting",
    "create_specification",
    "create_spec_version",
    "import_linkml_message_model",
    "add_codelist_entries",
    "save_mapping",
    "create_issue",
    "add_issue_comment",
)


@dataclass(frozen=True)
class GatewaySettings:
    backend_url: str
    participants_file: Path
    call_log_file: Path
    # Empty: no Semantic Treehouse tools.
    sth_mcp_url: str
    sth_tools: tuple[str, ...]
    host: str
    port: int
    # How often to check whether a participant's dataspace tools changed. 0: never.
    tools_poll_s: float
    # How often a subscriber's event stream reads STH for new issues and comments. 0: no events.
    events_poll_s: float
    # Agents may not comment on an STH issue that already has this many comments. 0: no limit.
    max_issue_comments: int
    # The planner's pipeline. Off unless both service URLs are set.
    message_translator_url: str
    message_translator_api_key: str
    matching_service_url: str
    # Optional on top of the pipeline: generating its mappings from STH's SSSOM export.
    sssom_to_jsonata_url: str
    pipeline_state_dir: Path

    @property
    def pipeline_enabled(self) -> bool:
        return bool(self.message_translator_url and self.matching_service_url)

    @classmethod
    def from_env(cls) -> "GatewaySettings":
        def env(name: str, default: str = "") -> str:
            return os.environ.get(name, "").strip() or default

        sth_tools = tuple(t.strip() for t in env("STH_TOOLS").split(",") if t.strip())
        return cls(
            backend_url=env("BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/"),
            participants_file=Path(
                env("GATEWAY_PARTICIPANTS_FILE", "../secrets/gateway-participants.json")
            ),
            call_log_file=Path(env("GATEWAY_CALL_LOG", "gateway-calls.jsonl")),
            sth_mcp_url=env("STH_MCP_URL"),
            sth_tools=sth_tools or DEFAULT_STH_TOOLS,
            host=env("GATEWAY_HOST", "127.0.0.1"),
            port=int(env("GATEWAY_PORT", "8000")),
            tools_poll_s=float(env("GATEWAY_TOOLS_POLL_S", "10")),
            events_poll_s=float(env("GATEWAY_EVENTS_POLL_S", "30")),
            max_issue_comments=int(env("GATEWAY_MAX_ISSUE_COMMENTS", "25")),
            message_translator_url=env("MESSAGE_TRANSLATOR_URL").rstrip("/"),
            message_translator_api_key=env("MESSAGE_TRANSLATOR_API_KEY"),
            matching_service_url=env("MATCHING_SERVICE_URL").rstrip("/"),
            sssom_to_jsonata_url=env("SSSOM_TO_JSONATA_URL").rstrip("/"),
            pipeline_state_dir=Path(env("GATEWAY_PIPELINE_DIR", "pipeline")),
        )
