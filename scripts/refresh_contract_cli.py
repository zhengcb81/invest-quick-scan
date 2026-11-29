"""Legacy IQS entry for the versioned query capability."""

__all__ = ["main"]


if __name__ == "__main__":
    from iqs_scan.query._contract_arguments import parse_refresh_args

    request = parse_refresh_args()

    from iqs_scan.query.refresh_contract_cli import execute

    raise SystemExit(execute(request))
else:
    from iqs_scan.query.refresh_contract_cli import main
