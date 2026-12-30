"""A push to a pull request cancels the CI runs on its earlier commits, and nothing else."""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).parents[3] / ".github/workflows"
#: name: workflow, YAML reading the key ``on`` as True
ON_PULL_REQUEST = {path.name: workflow for path in sorted(WORKFLOWS.glob("*.yml"))
                   if "pull_request" in (workflow := yaml.safe_load(path.read_text()))[True]}


def test_the_test_workflows_are_covered():
    assert {"ci.yml", "integration.yml"} <= set(ON_PULL_REQUEST)


@pytest.mark.parametrize("name", ON_PULL_REQUEST)
def test_only_a_pull_requests_older_runs_are_cancelled(name):
    concurrency = ON_PULL_REQUEST[name]["concurrency"]
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


@pytest.mark.parametrize("name", ["ci.yml", "integration.yml"])
def test_a_run_of_main_shares_its_group_with_no_other(name):
    """A shared group keeps one waiting run, so a third push to main would drop the second's."""
    group = ON_PULL_REQUEST[name]["concurrency"]["group"]
    assert group == "${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}"
