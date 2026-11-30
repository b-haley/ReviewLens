class DomainError(ValueError):
    """A domain invariant was violated."""


class ConfigurationError(ValueError):
    """Configuration is missing or invalid."""
