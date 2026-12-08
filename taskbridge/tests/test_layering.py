"""Architecture guards: layer import rules, application decoupling, legacy aliases."""
import ast
import importlib
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]

# package -> internal packages it may import (itself included)
ALLOWED = {
    'model': {'model'},
    'state': {'model', 'state'},
    'runtime': {'model', 'runtime'},
    'scheduling': {'model', 'scheduling'},
    'simulation': {'model', 'simulation'},
    'adapters': {'model', 'runtime', 'scheduling', 'adapters'},
    'legacy': {'model', 'state', 'runtime', 'scheduling', 'adapters', 'legacy'},
}


def internal_imports(path):
    """Yield the top-level taskbridge package of every internal import."""
    rel = path.relative_to(PKG).with_suffix('')
    package = list(rel.parts[:-1]) if rel.name != '__init__' else list(rel.parts[:-1])
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[:len(package) - node.level + 1] if node.level > 1 else package
                target = base + (node.module.split('.') if node.module else [])
                if target:
                    yield target[0], node.lineno
            elif (node.module or '').startswith('taskbridge.'):
                yield node.module.split('.')[1], node.lineno
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith('taskbridge.'):
                    yield alias.name.split('.')[1], node.lineno


def layer_files(layer):
    return sorted((PKG / layer).rglob('*.py'))


class LayeringTests(unittest.TestCase):
    def test_every_module_belongs_to_a_layer(self):
        top = sorted(p.name for p in PKG.glob('*.py'))
        self.assertEqual(top, ['__init__.py'])

    def test_layers_only_import_allowed_layers(self):
        for layer, allowed in ALLOWED.items():
            for path in layer_files(layer):
                for target, line in internal_imports(path):
                    with self.subTest(module=str(path.relative_to(PKG)), line=line, imports=target):
                        self.assertIn(target, allowed)

    def test_generic_layers_do_not_import_application_code(self):
        for layer in ('model', 'state', 'runtime', 'scheduling', 'simulation'):
            for path in layer_files(layer):
                for node in ast.walk(ast.parse(path.read_text())):
                    mods = ([node.module or ''] if isinstance(node, ast.ImportFrom)
                            else [a.name for a in node.names] if isinstance(node, ast.Import) else [])
                    for mod in mods:
                        with self.subTest(module=str(path.relative_to(PKG)), imports=mod):
                            self.assertNotIn('dpgen', mod)
                            self.assertNotIn('dpdispatcher', mod)

    def test_scheduling_layer_does_not_parse_task_ids(self):
        for path in layer_files('scheduling'):
            text = path.read_text()
            for needle in ("'.md.'", "'.fp.'", 'input.lammps', 'md.task', 'e3_'):
                with self.subTest(module=path.name, needle=needle):
                    self.assertNotIn(needle, text)


APPLICATION_VOCABULARY = (
    # DPDispatcher resources and file contract
    'cpu_per_node', 'gpu_per_node', 'memory_size', 'number_node', 'para_deg', 'group_size',
    'forward_files', 'backward_files', 'forward_common_files', 'work_base',
    # DP-GEN command templates, layout switches and science
    'restart', 'rank_relayout', 'lammps', 'dpgen', 'model_devi', 'abacus',
)


def code_tokens(path):
    """Identifiers and string constants of a module, excluding docstrings."""
    tree = ast.parse(path.read_text())
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.lineno, node.value
        elif isinstance(node, ast.Name):
            yield node.lineno, node.id
        elif isinstance(node, ast.Attribute):
            yield node.lineno, node.attr
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.arg)):
            yield getattr(node, 'lineno', 0), getattr(node, 'name', None) or node.arg


class VocabularyTests(unittest.TestCase):
    def test_generic_layers_do_not_speak_application_vocabulary(self):
        for layer in ('model', 'state', 'runtime', 'scheduling', 'simulation'):
            for path in layer_files(layer):
                for line, token in code_tokens(path):
                    lowered = token.lower()
                    for word in APPLICATION_VOCABULARY:
                        with self.subTest(module=str(path.relative_to(PKG)), line=line, word=word):
                            self.assertNotIn(word, lowered)


class LegacyAliasTests(unittest.TestCase):
    EXPECTED = {
        'core': ['TaskSpec', 'DependencyManager', 'LocalRuntime'],
        'dynamic': ['DynamicGraph', 'EventDrivenScheduler'],
        'slurm': ['Resources', 'SlurmRuntime', 'FIFOScheduler', 'LPTScheduler', 'contract_copy'],
        'multinode': ['AllocationResources', 'NodeAwareScheduler', 'NodeResourceManager', 'MultiNodeSlurmRuntime',
                      'NodeCapacity', 'PlacementRequest', 'Placement', 'task_request', 'contract_copy'],
        'strategy': ['ETAPredictor', 'Estimate'],
        'rulebased': ['EMAPredictor', 'JointScheduler', 'DAGAwareScheduler', 'ResourcePacking', 'JointPriority'],
        'execution': ['analyze_command', 'normalize_task_fields', 'select_payload'],
        'payload': ['write_payload_script'],
        'dpgen': ['capture_tasks', 'check_version', 'set_rank_relayout', 'OrderedSystemRelease'],
        'dpgen_rng': ['bind_dpgen_scientific_rng'],
        'rngtrace': ['trace_submissions'],
        'scientific_rng': ['ScientificRNGProvider'],
    }

    def test_old_module_paths_export_the_same_objects(self):
        from taskbridge.legacy.schedulers import FIFOScheduler
        from taskbridge.model import TaskSpec
        for old, names in self.EXPECTED.items():
            module = importlib.import_module('taskbridge.' + old)
            for name in names:
                with self.subTest(module=old, name=name):
                    self.assertTrue(hasattr(module, name))
        self.assertIs(importlib.import_module('taskbridge.core').TaskSpec, TaskSpec)
        self.assertIs(importlib.import_module('taskbridge.slurm').FIFOScheduler, FIFOScheduler)

    def test_old_module_paths_keep_old_defaults(self):
        import os
        import tempfile
        from unittest.mock import patch
        from taskbridge.adapters.dpdispatcher import DispatcherStaging
        from taskbridge.adapters.dpgen import dpgen_features, dpgen_history_features
        legacy_slurm = importlib.import_module('taskbridge.slurm')
        legacy_multi = importlib.import_module('taskbridge.multinode')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '1'}):
            single = legacy_slurm.SlurmRuntime(tmp, '1', 'n01', __file__)
            multi = legacy_multi.MultiNodeSlurmRuntime(tmp, '1')
        self.assertIsInstance(single.staging, DispatcherStaging)
        self.assertIsInstance(multi.staging, DispatcherStaging)
        self.assertIn('e3_md_step.sh', single.forbidden_commands)
        predictor = importlib.import_module('taskbridge.rulebased').EMAPredictor(None)
        self.assertIs(predictor.features, dpgen_features)
        self.assertIs(predictor.history, dpgen_history_features)
        # The layered API has no application defaults.
        from taskbridge.scheduling import EMAPredictor, attrs_features
        self.assertIs(EMAPredictor(None).features, attrs_features)
        from taskbridge.runtime import MultiNodeSlurmRuntime
        with self.assertRaises(TypeError):
            MultiNodeSlurmRuntime(tmp, '1')


if __name__ == '__main__':
    unittest.main()
