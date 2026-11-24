"""Historical ETA predictors: DP-GEN feature and history inference by default."""
from ..adapters.dpgen.scheduling import dpgen_features, dpgen_history_features
from ..scheduling.eta import EMAPredictor as _EMAPredictor
from ..scheduling.eta import ETAPredictor as _ETAPredictor


class ETAPredictor(_ETAPredictor):
    def __init__(self, history_path, output_path=None, features=None, history=None):
        super().__init__(history_path, output_path, features=features or dpgen_features,
                         history=history or dpgen_history_features)


class EMAPredictor(_EMAPredictor):
    def __init__(self, history_path, output_path=None, alpha=.35, online=True, features=None,
                 history=None):
        super().__init__(history_path, output_path, alpha=alpha, online=online,
                         features=features or dpgen_features,
                         history=history or dpgen_history_features)
