"""Discord loads lazily. Resolving it during plugin discovery deadlocks the loader."""


def handle(event_type, context):
    from hermes_plugins.alert_dedupe import install_thread_reuse

    install_thread_reuse()
