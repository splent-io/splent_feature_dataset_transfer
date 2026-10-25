"""
CLI commands contributed by splent_feature_dataset_transfer.

These commands are auto-discovered by the framework and exposed in the
SPLENT CLI under the ``feature:dataset_transfer`` group.

Usage::

    splent feature:dataset_transfer hello
"""

import click


@click.command("hello")
def hello():
    """An example command. Replace it with your own."""
    click.echo("  Hello from splent_feature_dataset_transfer!")


cli_commands = [hello]
