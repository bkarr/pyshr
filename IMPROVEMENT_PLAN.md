# pyshr Improvement Plan

This document outlines proposed improvements to the pyshr Python wrapper for libshr, organized by priority and implementation complexity.

## ⚠️ CRITICAL CONSTRAINT: NO BREAKING CHANGES

**Production code depends on this wrapper. All improvements must be 100% backward compatible.**

### Backward Compatibility Requirements

1. **All existing methods must continue to work exactly as before**
2. **All existing return values and behaviors must be preserved**
3. **No removal of any public APIs** (methods, classes, constants)
4. **Deprecation warnings are acceptable, removal is not**
5. **New functionality must be additive only**
6. **Version numbering**: Patch (0.3.x) or minor (0.4.0) versions only, no major version bumps

### Approved Approaches

✅ **Add new methods alongside old ones** (e.g., `try_remove()` + keep `remove()`)
✅ **Add properties alongside methods** (e.g., `count` property + keep `count()` method)
✅ **Convert to enums while keeping is_valid()** (keep old API, add enum benefits)
✅ **Add type hints** (purely additive, no runtime impact)
✅ **Add context manager support** (additive, doesn't change existing usage)
✅ **Improve error messages** (better messages, same exception types work)
✅ **Add logging** (disabled by default, purely additive)

❌ **Remove methods** (breaks existing code)
❌ **Change return types** (breaks existing code)
❌ **Remove is_valid() methods** (breaks existing code)
❌ **Change exception raising behavior** (breaks existing error handling)

## Priority Levels
- **P0 (Critical)**: Essential improvements that fix design issues or add critical functionality
- **P1 (High)**: Important improvements that significantly enhance usability
- **P2 (Medium)**: Nice-to-have improvements that improve code quality
- **P3 (Low)**: Optional improvements for future consideration

## Complexity Estimates
- **Small**: 1-2 hours
- **Medium**: 2-8 hours
- **Large**: 1-2 days
- **X-Large**: 2+ days

---

## Phase 1: Critical Improvements (P0)

### 1.1 Context Manager Support
**Priority**: P0
**Complexity**: Small
**Dependencies**: None

**Tasks**:
- [ ] Add `__enter__()` method to SharedQueue class
- [ ] Add `__exit__()` method to SharedQueue class with proper cleanup
- [ ] Handle exceptions during cleanup gracefully
- [ ] Update docstring to show context manager usage
- [ ] Add unit test for context manager behavior
- [ ] Add unit test for exception handling in context manager

**Benefits**:
- Prevents resource leaks from unclosed queues
- Follows Python best practices
- Makes code safer and more Pythonic

**Implementation Notes**:
```python
def __enter__(self):
    return self

def __exit__(self, exc_type, exc_val, exc_tb):
    if self.pq[0] != ffi.NULL:
        try:
            self.close()
        except ShareException:
            pass
    return False
```

---

### 1.2 Exception Hierarchy
**Priority**: P0
**Complexity**: Medium
**Dependencies**: None

**Tasks**:
- [ ] Create specific exception classes (QueueEmptyError, QueueFullError, etc.)
- [ ] Create mapping dictionary from status codes to exception types
- [ ] Implement `_check_status()` helper function
- [ ] Refactor all exception raising to use specific exception types
- [ ] Update `__all__` exports to include new exception types
- [ ] Document all exception types in module docstring
- [ ] Add unit tests for each exception type
- [ ] Update CLAUDE.md with exception handling patterns

**Exception Classes to Create**:
- `ShareException` (base, already exists)
- `QueueEmptyError` - SH_ERR_EMPTY
- `QueueFullError` - SH_ERR_LIMIT
- `InvalidArgumentError` - SH_ERR_ARG
- `OutOfMemoryError` - SH_ERR_NOMEM
- `PermissionError` - SH_ERR_ACCESS (note: conflicts with builtin)
- `ExistenceError` - SH_ERR_EXIST
- `InvalidStateError` - SH_ERR_STATE
- `PathError` - SH_ERR_PATH
- `NotSupportedError` - SH_ERR_NOSUPPORT
- `SystemError` - SH_ERR_SYS (note: conflicts with builtin)
- `ConflictError` - SH_ERR_CONFLICT
- `NoMatchError` - SH_ERR_NO_MATCH

**Benefits**:
- Enables specific exception handling (catch only empty queue errors)
- Better error diagnostics
- More Pythonic error handling

---

### 1.3 Add try_remove() Methods
**Priority**: P0
**Complexity**: Small
**Dependencies**: None
**Breaking**: NO - Purely additive

**Tasks**:
- [ ] Add `try_remove()` that returns `None` on empty queue instead of `[]`
- [ ] Add `try_remove_wait()` for consistency
- [ ] Add `try_remove_timedwait()` for consistency
- [ ] **Keep existing `remove()` methods unchanged** - they still return `[]` on empty
- [ ] Update docstrings to document both approaches
- [ ] Add unit tests for new methods
- [ ] Update CLAUDE.md with usage patterns for both APIs

**Rationale**:
- Existing code continues to work with `remove()` returning `[]`
- New code can use more Pythonic `try_remove()` returning `None`
- No breaking changes to production code
- Provides better API without disruption

**Implementation Notes**:
```python
def try_remove(self):
    """Remove item from queue without blocking.

    Returns:
        List of items from queue, or None if queue is empty.
    """
    item = lib.shr_q_remove(self.pq[0], self.buff, self.buff_sz)
    if item.status == lib.SH_ERR_EMPTY:
        return None  # Different from remove() which returns []
    if item.status:
        raise ShareException('try_remove', ShareError.text[item.status])
    return self.__to_list(item)

# Keep existing remove() unchanged for backward compatibility
def remove(self):
    """Remove item from queue without blocking.

    Returns:
        List of items from queue, or empty list if queue is empty.
    """
    # Existing implementation unchanged
    ...
```

---

## Phase 2: High Priority Improvements (P1)

### 2.1 Use Python Enums (Non-Breaking)
**Priority**: P1
**Complexity**: Small
**Dependencies**: None
**Breaking**: NO - Keep old API

**Tasks**:
- [ ] Import `enum.IntEnum` at module level
- [ ] Convert `SQMode` to IntEnum (values stay the same)
- [ ] Convert `SQEvent` to IntEnum (values stay the same)
- [ ] Convert `SHType` to IntEnum (values stay the same)
- [ ] **Keep `is_valid()` static methods** - mark as legacy but keep working
- [ ] Add docstring note that enum membership can also be used
- [ ] Add unit tests for enum behavior
- [ ] Add unit tests that old `is_valid()` still works
- [ ] Update docstrings with both usage examples

**Benefits**:
- Type safety
- Better IDE support
- Automatic validation
- More Pythonic
- **100% backward compatible**

**Implementation Notes**:
```python
from enum import IntEnum

class SQMode(IntEnum):
    """Queue access mode.

    Can be used as enum or as integer constants (backward compatible).
    """
    IMMUTABLE = 0
    READ_ONLY = 1
    WRITE_ONLY = 2
    READWRITE = 3

    @staticmethod
    def is_valid(mode):
        """Check if mode is valid (legacy method, kept for compatibility).

        Modern code can use: mode in SQMode
        """
        if mode is None:
            return False
        if not isinstance(mode, int):
            return False
        try:
            SQMode(mode)
            return True
        except ValueError:
            return False

# Old code still works:
if SQMode.is_valid(mode):  # Still works!
    ...

# New code can also use:
if mode in SQMode:
    ...
```

**Non-Breaking**: IntEnum is a subclass of int, so all existing integer comparisons and operations continue to work exactly as before.

---

### 2.2 Add Type Hints
**Priority**: P1
**Complexity**: Large
**Dependencies**: 2.1 (Enums make types clearer)

**Tasks**:
- [ ] Add `from typing import ...` imports
- [ ] Add type hints to all SharedQueue methods
- [ ] Add type hints to all helper functions
- [ ] Add type hints to class attributes
- [ ] Add return type hints
- [ ] Create py.typed marker file for PEP 561 compliance
- [ ] Run mypy type checker and fix issues
- [ ] Add mypy to CI/CD (if exists)
- [ ] Document type hints in CLAUDE.md

**Type Annotation Priority**:
1. Public API methods (add, remove, etc.)
2. `__init__` and magic methods
3. Private helper methods
4. Module-level constants

**Benefits**:
- Better IDE autocomplete
- Catches type errors at development time
- Self-documenting code
- Enables static analysis tools

---

### 2.3 Add Properties (Keep Methods)
**Priority**: P1
**Complexity**: Small
**Dependencies**: 2.2 (Type hints make this cleaner)
**Breaking**: NO - Additive only

**Tasks**:
- [ ] Add `count` as `@property` (calls existing `count()` method internally)
- [ ] Add `buffer_size` as `@property` (calls existing `buffer()` method)
- [ ] Add `will_discard` as `@property` (calls existing method)
- [ ] Add `will_lifo` as `@property` (calls existing method)
- [ ] Add `name` as `@property` (if stored in init)
- [ ] Add `mode` as `@property` (if stored in init)
- [ ] **Keep all existing methods unchanged and working**
- [ ] Update docstrings to mention both property and method access
- [ ] Add unit tests for properties
- [ ] Add unit tests that methods still work

**Non-Breaking Approach**:
```python
class SharedQueue:
    @property
    def count(self) -> int:
        """Number of items currently in the queue.

        Can also be accessed via count() method for backward compatibility.
        """
        return self.count()

    def count(self) -> int:
        """Count of items on queue.

        Note: Also available as .count property.
        """
        return int(lib.shr_q_count(self.pq[0]))

# Both work:
n = q.count()  # Old code - still works!
n = q.count    # New code - cleaner!
```

**Rationale**: Properties are more Pythonic for read-only data access, but keeping methods ensures zero breakage for production code.

---

### 2.4 Consolidate Time Conversion Logic
**Priority**: P1
**Complexity**: Small
**Dependencies**: 2.2 (Type hints)

**Tasks**:
- [ ] Create `_float_to_timespec(time: float)` helper method
- [ ] Create `_timespec_to_float(ts)` helper method (for symmetry)
- [ ] Refactor `exceeds_idle_time()` to use helper
- [ ] Refactor `timelimit()` to use helper
- [ ] Refactor `target_delay()` to use helper
- [ ] Refactor `add_timedwait()` to use helper
- [ ] Refactor `addv_timedwait()` to use helper
- [ ] Refactor `remove_timedwait()` to use helper
- [ ] Refactor `event_timedwait()` to use helper
- [ ] Refactor `clean()` to use helper
- [ ] Add unit tests for time conversion edge cases
- [ ] Test negative times, zero, very large values

**Benefits**:
- DRY principle
- Consistent time handling
- Easier to fix bugs in one place
- Easier to add validation (negative time, overflow)

---

### 2.5 Improve Error Messages
**Priority**: P1
**Complexity**: Medium
**Dependencies**: 1.2 (Exception Hierarchy), 1.3 (Store queue name)

**Tasks**:
- [ ] Store queue name as instance attribute in `__init__`
- [ ] Store queue mode as instance attribute in `__init__`
- [ ] Update all exception messages to include queue name
- [ ] Update all exception messages to include operation context
- [ ] Add parameter names to validation error messages
- [ ] Add expected vs actual values to error messages
- [ ] Create helper function for formatted error messages
- [ ] Add unit tests that verify error message content
- [ ] Update CLAUDE.md with error message examples

**Example Improvements**:
```python
# Before
raise ShareException('add', ShareError.text[status])

# After
raise QueueFullError(
    f"Failed to add item to queue '{self.name}' (mode={self.mode}): "
    f"queue limit reached (max={self.max_depth})"
)
```

---

## Phase 3: Medium Priority Improvements (P2)

### 3.1 Simplify Validation with Helper Functions
**Priority**: P2
**Complexity**: Small
**Dependencies**: 1.2 (Exception Hierarchy), 2.2 (Type hints)

**Tasks**:
- [ ] Create `_validate_type(value, expected, param_name)` helper
- [ ] Create `_validate_not_none(value, param_name)` helper
- [ ] Create `_validate_positive(value, param_name)` helper
- [ ] Create `_validate_range(value, min, max, param_name)` helper
- [ ] Refactor all validation code to use helpers
- [ ] Add unit tests for validation helpers
- [ ] Consider using decorators for common validations

**Benefits**:
- Consistent validation messages
- Less code duplication
- Easier to add new validations

---

### 3.2 Improve Type Vector Logic
**Priority**: P2
**Complexity**: Medium
**Dependencies**: 2.1 (Enums), 2.2 (Type hints)

**Tasks**:
- [ ] Create type handler registry/dispatch table
- [ ] Create handler functions for each SHType
- [ ] Refactor `__to_vector()` to use dispatch table
- [ ] Add support for numpy arrays (if appropriate)
- [ ] Add support for datetime objects (convert to timestamp)
- [ ] Improve error messages for unsupported types
- [ ] Add unit tests for all supported types
- [ ] Add unit tests for type conversion edge cases
- [ ] Document supported types and conversions

**Current Issues**:
- Repetitive if/elif chains
- Hard to add new types
- Inconsistent type detection logic

---

### 3.3 Add Logging Support
**Priority**: P2
**Complexity**: Small
**Dependencies**: None

**Tasks**:
- [ ] Import logging module
- [ ] Create module-level logger with `logging.getLogger(__name__)`
- [ ] Add DEBUG logging to queue lifecycle (create, open, close, destroy)
- [ ] Add DEBUG logging to add/remove operations (with counts)
- [ ] Add INFO logging for significant events
- [ ] Add WARNING logging for potential issues
- [ ] Document logging usage in CLAUDE.md
- [ ] Add example of enabling logging in docstrings
- [ ] Ensure no logging by default (use NullHandler)

**Logging Locations**:
- `__init__`: Queue creation/opening
- `close()`/`destroy()`: Resource cleanup
- `add()`/`addv()`: Items added (at DEBUG level)
- `remove()`: Items removed (at DEBUG level)
- Event subscriptions
- Configuration changes (level, timelimit, etc.)

---

### 3.4 Improve Documentation
**Priority**: P2
**Complexity**: Medium
**Dependencies**: Multiple (cleaner after other improvements)

**Tasks**:
- [ ] Add comprehensive module-level docstring
- [ ] Add detailed class docstrings with examples
- [ ] Add detailed method docstrings with Args/Returns/Raises
- [ ] Add usage examples to docstrings
- [ ] Create examples/ directory with sample scripts
- [ ] Create example: simple producer-consumer
- [ ] Create example: typed vector usage
- [ ] Create example: event monitoring
- [ ] Create example: time limits and expiration
- [ ] Generate API documentation with Sphinx
- [ ] Add docstring examples to pytest doctests

**Documentation Standards**:
- Use Google or NumPy docstring format
- Include type information (or rely on type hints)
- Provide examples for complex methods
- Document thread-safety and process-safety
- Document performance characteristics

---

### 3.5 Remove Python 2 Compatibility
**Priority**: P2
**Complexity**: Small
**Dependencies**: None

**Tasks**:
- [ ] Remove `from __future__ import print_function`
- [ ] Remove `from builtins import int`
- [ ] Remove any other Python 2 compatibility imports
- [ ] Update setup.py to specify `python_requires='>=3.8'`
- [ ] Search for any Python 2 idioms and update
- [ ] Update .gitignore to remove Python 2 artifacts
- [ ] Update CI/CD to remove Python 2 testing (if exists)

**Benefits**:
- Cleaner code
- Clear Python version support
- Can use Python 3+ features without compatibility concerns

---

## Phase 4: Low Priority / Future Improvements (P3)

### 4.1 Add Comprehensive Unit Tests
**Priority**: P3
**Complexity**: X-Large
**Dependencies**: All other improvements (easier to test clean code)

**Tasks**:
- [ ] Set up pytest test infrastructure
- [ ] Create tests/test_basic.py for basic operations
- [ ] Create tests/test_vectors.py for vector operations
- [ ] Create tests/test_events.py for event handling
- [ ] Create tests/test_timeout.py for timeout operations
- [ ] Create tests/test_errors.py for error conditions
- [ ] Create tests/test_concurrent.py for multi-process scenarios
- [ ] Add fixtures for queue setup/teardown
- [ ] Add parametrized tests for all data types
- [ ] Aim for >80% code coverage
- [ ] Set up coverage reporting
- [ ] Add pytest configuration to setup.py or pyproject.toml
- [ ] Document how to run tests in CLAUDE.md

**Test Categories**:
1. Unit tests (single queue, single process)
2. Integration tests (multiple processes)
3. Error condition tests
4. Performance tests (optional)
5. Memory leak tests (optional)

---

### 4.2 Add CI/CD Pipeline
**Priority**: P3
**Complexity**: Medium
**Dependencies**: 4.1 (Unit tests)

**Tasks**:
- [ ] Create GitHub Actions workflow (or equivalent)
- [ ] Add test matrix for multiple Python versions (3.8, 3.9, 3.10, 3.11, 3.12)
- [ ] Add test matrix for multiple platforms (Linux, macOS)
- [ ] Add linting step (flake8 or ruff)
- [ ] Add type checking step (mypy)
- [ ] Add code coverage reporting
- [ ] Add automatic version tagging on release
- [ ] Add automatic PyPI publishing on tag
- [ ] Document CI/CD in CLAUDE.md

---

### 4.3 Add Performance Optimizations
**Priority**: P3
**Complexity**: Large
**Dependencies**: 4.1 (Tests to verify correctness)

**Tasks**:
- [ ] Profile common operations to identify bottlenecks
- [ ] Cache frequently used CFFI objects
- [ ] Optimize `__to_vector()` hot path
- [ ] Optimize `__to_list()` hot path
- [ ] Consider using `ffi.buffer()` for zero-copy where possible
- [ ] Add benchmarking suite
- [ ] Document performance characteristics
- [ ] Add performance regression tests

**Note**: Only pursue if profiling shows significant overhead from Python layer

---

### 4.4 Add Async/Await Support
**Priority**: P3
**Complexity**: X-Large
**Dependencies**: Python 3.7+, potentially threading/asyncio complexity

**Tasks**:
- [ ] Research feasibility of async wrapper
- [ ] Create async variants of blocking methods
- [ ] Use threading + asyncio for bridging synchronous C calls
- [ ] Add `async def remove_async()` using `asyncio.to_thread()`
- [ ] Add `async def add_async()` for consistency
- [ ] Create comprehensive async examples
- [ ] Add async tests
- [ ] Document async usage and limitations

**Challenges**:
- libshr is synchronous C library
- Would need thread pool for non-blocking behavior
- Signal-based notifications complicate async integration

**Alternative**: Document integration with asyncio event loop manually

---

### 4.5 Add Type Stubs Package
**Priority**: P3
**Complexity**: Small
**Dependencies**: 2.2 (Type hints)

**Tasks**:
- [ ] Create pyshr-stubs package
- [ ] Generate .pyi stub files
- [ ] Publish stubs to PyPI
- [ ] Add typeshed PR (optional)

**Note**: Only needed if type hints in source are insufficient

---

## Implementation Strategy

### Recommended Order (All Non-Breaking)

**Sprint 1** (Foundation - v0.4.0):
1. Context Manager Support (1.1) - ✅ Non-breaking
2. Exception Hierarchy (1.2) - ✅ Non-breaking (specific exceptions inherit from base)
3. Add try_remove() Methods (1.3) - ✅ Non-breaking (additive)
4. Remove Python 2 Compatibility (3.5) - ✅ Non-breaking (Python 2 already unsupported)

**Sprint 2** (Type Safety - v0.5.0):
1. Use Python Enums (2.1) - ✅ Non-breaking (keep is_valid())
2. Add Type Hints (2.2) - ✅ Non-breaking (no runtime impact)
3. Add Properties (2.3) - ✅ Non-breaking (keep methods)

**Sprint 3** (Code Quality - v0.6.0):
1. Consolidate Time Conversion (2.4) - ✅ Non-breaking (internal refactor)
2. Improve Error Messages (2.5) - ✅ Non-breaking (better messages, same exceptions)
3. Simplify Validation (3.1) - ✅ Non-breaking (internal helpers)
4. Add Logging Support (3.3) - ✅ Non-breaking (disabled by default)

**Sprint 4** (Polish - v0.7.0):
1. Improve Type Vector Logic (3.2) - ✅ Non-breaking (internal refactor)
2. Improve Documentation (3.4) - ✅ Non-breaking
3. Add Unit Tests (4.1) - ✅ Non-breaking

**Future** (Optional):
- CI/CD Pipeline (4.2) - ✅ Non-breaking
- Performance Optimizations (4.3) - ✅ Non-breaking (must maintain behavior)
- Async Support (4.4) - ✅ Non-breaking (new async methods added)
- Type Stubs (4.5) - ✅ Non-breaking

**All sprints maintain 100% backward compatibility with production code.**

---

## No Breaking Changes - Backward Compatibility Strategy

**ALL improvements must maintain 100% backward compatibility with existing production code.**

### Additive-Only Changes

1. **Exception Types**: New specific exceptions inherit from `ShareException`, so existing `except ShareException:` continues to work
2. **try_remove()**: New methods added, existing `remove()` unchanged
3. **Enum conversion**: `SQMode.is_valid()` kept working, enum benefits added on top
4. **Properties**: Added alongside methods, both work
5. **Type hints**: Purely additive, no runtime impact
6. **Context managers**: New `with` support added, existing usage unchanged
7. **Logging**: Disabled by default, purely opt-in

### Version Strategy

Since no breaking changes:
- **Patch versions** (0.3.x): Bug fixes only
- **Minor versions** (0.4.0, 0.5.0): New features, all backward compatible
- **No major version bump needed**: No breaking changes means we stay in 0.x series

### Compatibility Promise

```python
# All existing code continues to work exactly as before:

# Old style - all still work
q = SharedQueue('myqueue', SQMode.READWRITE, 100)
q.add('data')
count = q.count()
items = q.remove()  # Returns [] on empty
if SQMode.is_valid(mode):
    ...

# New style - additional options
with SharedQueue('myqueue', SQMode.READWRITE, 100) as q:
    q.add('data')
    count = q.count  # Property
    items = q.try_remove()  # Returns None on empty
    if mode in SQMode:  # Enum membership
        ...
```

---

## Testing Strategy

Each improvement should include:

1. **Unit Tests**: Test the specific functionality
2. **Integration Tests**: Test interaction with libshr
3. **Regression Tests**: Ensure existing functionality still works
4. **Documentation Tests**: Verify examples in docstrings work

### Test Coverage Goals

- Minimum: 70% line coverage
- Target: 80% line coverage
- Stretch: 90% line coverage

---

## Documentation Updates

For each change, update:

1. Method/class docstrings
2. CLAUDE.md with new patterns
3. README.md with updated examples
4. CHANGELOG.md with version changes
5. Example scripts (if applicable)

---

## Success Metrics

- [ ] All tests pass
- [ ] Test coverage >80%
- [ ] No mypy type errors
- [ ] No flake8/ruff linting errors
- [ ] All docstrings complete
- [ ] Examples run successfully
- [ ] Documentation builds without errors
- [ ] No memory leaks in long-running tests

---

## Notes

- Each task should be implemented in a separate branch
- Each task should have comprehensive tests before merging
- Breaking changes should be clearly documented
- Consider user feedback before implementing breaking changes
- Performance should not regress
