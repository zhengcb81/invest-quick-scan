"""Historic grant settings are inert while genuine work leases are bounded."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from iqs_scan.workbench.dashboard_service import ProductError, validate_config
from iqs_scan.workbench import dashboard_prepare as prepare


@pytest.mark.parametrize('value', [None, -1, 14400, "historical"])
def test_old_grant_duration_does_not_prevent_workbench_configuration(tmp_path, value):
    config = validate_config({'prepare': {'delegation_ttl_seconds': value}}, tmp_path)
    assert prepare._timeouts(config) == (900, 300)


def test_future_work_lease_is_separate_from_existing_grants_and_preparation_timeout(tmp_path):
    config = validate_config({'prepare': {'work_lease_seconds': 3600, 'delegation_ttl_seconds': 43200}}, tmp_path)
    assert config['prepare']['work_lease_seconds'] == 3600
    assert prepare._timeouts(config) == (900, 300)


@pytest.mark.parametrize('bad', [True, False, 0, -1, 86401, 600.0, '3600', None, float('inf'), float('nan')])
def test_invalid_future_lease_rejected_before_original_prepare(tmp_path, bad):
    with pytest.raises(ProductError):
        validate_config({'prepare': {'work_lease_seconds': bad}}, tmp_path)
    with pytest.raises(prepare.DashboardPrepareError):
        prepare._timeouts({'prepare': {'work_lease_seconds': bad}})
