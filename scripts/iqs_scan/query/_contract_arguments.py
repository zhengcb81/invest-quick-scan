"""Parse requests without opening contract schemas or validation dependencies."""

from argparse import Namespace
from collections.abc import Sequence
from pathlib import Path

from ..foundation.api import RuntimeArgumentParser


def parse_query_args(argv: Sequence[str] | None = None) -> Namespace:
    parser=RuntimeArgumentParser(description='Fixed offline query validator; file paths are trusted process configuration.')
    parser.add_argument('--input',required=True)
    parser.add_argument('--operation',required=True,
        choices=('request','originals','bindings','seal','response','query-hash',
            'pool-request','pool-query-hash','pool-index','pool-response','field-assessment',
            'pool-field-assessment','qualified-pool-index','qualified-pool-response',
            'review-lead-request','review-lead-response','research-request','research-query-hash',
            'research-build','research-response','scoped-pool-index','scoped-pool-response',
            'capabilities-request','capabilities-build','capabilities-response',
            'facts-capabilities','facts-request','facts-query-hash','facts-build','facts-response',
            'facts-export-response'))
    return parser.parse_args(argv)


def parse_refresh_args(argv: Sequence[str] | None = None) -> Namespace:
    parser=RuntimeArgumentParser(description='Fixed offline preview validator. Never authenticates a supplied owner JSON.')
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--operation', choices=('request', 'policy', 'preview', 'validate-preview',
                                                 'inspect-preview', 'targets', 'frozen-record'), required=True)
    return parser.parse_args(argv)
