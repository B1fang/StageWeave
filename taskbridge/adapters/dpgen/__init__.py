"""DP-GEN adapter: native Task capture, scheduler-visible attrs, legacy Joint
priority, scientific RNG binding and RNG audit hooks."""
from .capture import OrderedSystemRelease, capture_tasks, check_version, set_rank_relayout
from .launch import analyze_dpgen_command, normalize_task_fields
from .scheduling import JointPriority, dpgen_features, dpgen_history_features, dpgen_task_attrs

__all__ = ['JointPriority', 'OrderedSystemRelease', 'analyze_dpgen_command', 'capture_tasks', 'check_version',
           'dpgen_features', 'dpgen_history_features', 'dpgen_task_attrs', 'normalize_task_fields',
           'set_rank_relayout']
