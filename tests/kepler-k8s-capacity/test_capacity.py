from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
KEPLER = (ROOT / "modules/hosts/kepler/default.nix").read_text()
K3S_CLUSTER = (ROOT / "modules/hosts/kepler/k3s-cluster.nix").read_text()


def test_kepler_runs_three_k3s_workers_at_reduced_capacity():
    assert "kepler.k3s.workerCount = 3;" in KEPLER
    assert "kepler.k3s.workerVcpu = 3;" in KEPLER
    assert "kepler.k3s.workerMem = 8192;" in KEPLER
    assert "mem = 3072;" in K3S_CLUSTER


def test_control_plane_has_priority_without_serializing_etcd():
    assert 'serviceConfig.CPUWeight = 200;' in K3S_CLUSTER
    assert 'serviceConfig.CPUWeight = 100;' in K3S_CLUSTER
    assert 'after = ["microvm@${pred}.service"];' in K3S_CLUSTER
    assert 'lib.genAttrs workerNames (_: "cp-1")' in K3S_CLUSTER
