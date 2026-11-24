import unittest
import shlex
import tempfile
from pathlib import Path

from taskbridge.adapters.dpgen import analyze_dpgen_command, normalize_task_fields
from taskbridge.runtime.launch import analyze_command, select_payload


class ExecutionAdapterTests(unittest.TestCase):
    def test_explicit_srun_is_resolved(self):
        result = analyze_command(
            "srun -N 2 --ntasks-per-node=4 --cpus-per-task=2 --gres=dcu:1 --mpi=pmix lmp -in input.lammps")
        self.assertEqual(result.status, "resolved")
        self.assertEqual((result.nodes, result.ranks_per_node, result.total_ranks, result.cpus_per_rank), (2, 4, 8, 2))
        self.assertTrue(result.allow_cross_node)
        self.assertEqual(result.payload, "lmp -in input.lammps")
        self.assertEqual(result.dcus_per_node, 1)

    def test_explicit_mpirun_is_resolved(self):
        result = analyze_command(
            "mpirun -np 8 -npernode 4 --cpus-per-proc 2 lmp -in input.lammps",
            default_nodes=2,
        )
        self.assertEqual(result.status, "resolved")
        self.assertEqual((result.total_ranks, result.ranks_per_node, result.cpus_per_rank), (8, 4, 2))

    def test_torchrun_is_resolved(self):
        result = analyze_command(
            "torchrun --nnodes=2 --nproc-per-node=2 --cpus-per-task=4 train.py")
        self.assertEqual(result.status, "resolved")
        self.assertEqual((result.total_ranks, result.ranks_per_node), (4, 2))
        self.assertEqual(result.mode, "ddp")

    def test_direct_program_is_original_only(self):
        result = analyze_command("lmp -in input.lammps")
        self.assertEqual(result.status, "original_only")
        self.assertEqual(result.launcher, "direct")

    def test_shell_wrapper_and_composite_are_original_only(self):
        result = analyze_command("bash -c 'dp train input.json' && dp freeze")
        self.assertEqual(result.status, "original_only")
        self.assertIn("composite", result.reason)

    def test_opaque_wrapper_with_launcher_is_rejected(self):
        result = analyze_command("bash run.sh && srun -n2 lmp -in input.lammps")
        self.assertEqual(result.status, "reject")
        self.assertIn("nested launcher", result.reason)

    def test_dpgen_restart_srun_template_is_resolved(self):
        launcher = "srun -N2 -n4 -c2 --mpi=pmix singularity exec /apps/lammps.sif lmp"
        body = ("{ if [ ! -f dpgen.restart.10000 ]; then " + launcher +
                " -i input.lammps -v restart 0; else " + launcher +
                " -i input.lammps -v restart 1; fi }")
        result = analyze_dpgen_command("/bin/bash -c " + shlex.quote(body),
                                       {"number_node": 2, "cpu_per_node": 8, "gpu_per_node": 0})
        self.assertEqual(result.status, "resolved")
        self.assertEqual((result.total_ranks, result.ranks_per_node, result.cpus_per_rank), (4, 2, 2))
        # ``if [ ! -f marker ]``: restart 0 runs while the marker is absent.
        self.assertEqual(result.conditional["absent_label"], "restart=0")
        self.assertEqual(result.conditional["present_label"], "restart=1")
        # Without the DP-GEN adapter the template is an opaque wrapper around a
        # launcher, which the generic parser refuses (no nested launchers).
        self.assertEqual(analyze_command("/bin/bash -c " + shlex.quote(body)).status, "reject")
        with tempfile.TemporaryDirectory() as tmp:
            payload, value = select_payload(result.as_contract(), tmp)
            self.assertIn('restart 0', payload)
            self.assertEqual(value, 'restart=0')
            Path(tmp, 'dpgen.restart.10000').write_text('restart')
            payload, value = select_payload(result.as_contract(), tmp)
            self.assertIn('restart 1', payload)
            self.assertEqual(value, 'restart=1')

    def test_restart_branches_with_different_topology_are_original_only(self):
        result = analyze_dpgen_command(
            "if [ ! -f restart ]; then srun -N1 -n2 -c2 lmp; else srun -N2 -n4 -c2 lmp; fi",
            {"number_node": 2, "cpu_per_node": 8},
        )
        self.assertEqual(result.status, "original_only")

    def test_missing_rank_or_cpu_is_not_guessed(self):
        result = analyze_command("srun -N1 lmp -in input.lammps")
        self.assertEqual(result.status, "original_only")
        self.assertIn("explicitly declare", result.reason)

    def test_stage_conflict_is_rejected(self):
        result, fields = normalize_task_fields(
            "srun -N2 -n4 -c4 lmp -in input.lammps",
            {"number_node": 1, "cpu_per_node": 8, "gpu_per_node": 0},
        )
        self.assertEqual(result.status, "reject")
        self.assertEqual(fields["placement_policy"], "reject")

    def test_group_and_parallel_degree_are_budget_metadata(self):
        result, fields = normalize_task_fields(
            "lmp -in input.lammps",
            {"number_node": 1, "cpu_per_node": 8, "gpu_per_node": 1, "group_size": 4, "para_deg": 2, "memory_size": 20},
        )
        self.assertEqual(result.status, "original_only")
        self.assertEqual(fields["execution"]["stage_budget"]["group_size"], 4)
        self.assertEqual(fields["execution"]["stage_budget"]["para_deg"], 2)
        self.assertEqual(fields["execution"]["stage_budget"]["memory_per_node_mib"], 20480)


if __name__ == "__main__":
    unittest.main()
