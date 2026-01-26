# pyshr Improvement Roadmap

Quick reference for implementation progress. See `IMPROVEMENT_PLAN.md` for detailed tasks.

## ⚠️ CRITICAL: NO BREAKING CHANGES ALLOWED

**Production code depends on this wrapper. ALL improvements are backward compatible.**

All existing APIs, methods, return values, and behaviors remain unchanged.
New functionality is added alongside existing code, never replacing it.

## Legend
- ⬜ Not Started
- 🟨 In Progress
- ✅ Completed
- ⏸️ Blocked/Paused
- ✅ Non-Breaking (all items are non-breaking)

---

## Sprint 1: Foundation (Priority: Critical)

### 1.1 Context Manager Support
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
✅ **Breaking**: No - Purely additive

**Checklist**:
- [ ] Implement `__enter__()` and `__exit__()`
- [ ] Add tests
- [ ] Update documentation
- [ ] Verify existing usage patterns still work

**Backward Compatibility**: Existing code without `with` statement continues to work unchanged.

---

### 1.2 Exception Hierarchy
⬜ **Status**: Not Started
⬜ **Effort**: Medium (2-8 hours)
✅ **Breaking**: No - All inherit from ShareException

**Checklist**:
- [ ] Create specific exception classes (all inherit from ShareException)
- [ ] Create status-to-exception mapping
- [ ] Implement `_check_status()` helper
- [ ] Update exception raising to use specific types
- [ ] Add tests for new exception types
- [ ] Add tests that `except ShareException:` still catches all
- [ ] Update documentation

**Backward Compatibility**: Existing `except ShareException:` catches all new exception types since they inherit from it.

---

### 1.3 Add try_remove() Methods
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
✅ **Breaking**: No - Additive only
⬜ **Dependencies**: None

**Checklist**:
- [ ] Add `try_remove()` that returns None on empty
- [ ] Add `try_remove_wait()` for consistency
- [ ] Add `try_remove_timedwait()` for consistency
- [ ] Keep existing `remove()` methods unchanged (still return [])
- [ ] Add tests for new methods
- [ ] Add tests that old methods still work
- [ ] Update documentation for both approaches

**Backward Compatibility**: Existing `remove()` methods unchanged. New `try_remove()` methods provide alternative API.

---

### 3.5 Remove Python 2 Compatibility
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
✅ **Breaking**: No (Python 2 already unsupported)

**Checklist**:
- [ ] Remove `__future__` imports
- [ ] Remove `from builtins import int`
- [ ] Update setup.py with `python_requires='>=3.8'`
- [ ] Clean up any Python 2 idioms
- [ ] Update documentation

**Backward Compatibility**: No impact since Python 2 is already unsupported. Only affects installation on Python 2 (which already doesn't work).

---

## Sprint 2: Type Safety (Priority: High)

### 2.1 Use Python Enums
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
✅ **Breaking**: No - Keep is_valid() methods

**Checklist**:
- [ ] Convert SQMode, SQEvent, SHType to IntEnum
- [ ] **Keep `is_valid()` methods working** (mark as legacy)
- [ ] Update internal code to optionally use enum features
- [ ] Add tests for enum behavior
- [ ] Add tests that is_valid() still works
- [ ] Document both old and new usage patterns

**Backward Compatibility**: IntEnum is a subclass of int, so all integer operations work. is_valid() methods kept for existing code.

---

### 2.2 Add Type Hints
⬜ **Status**: Not Started
⬜ **Effort**: Large (1-2 days)
⬜ **Breaking**: No
⬜ **Dependencies**: 2.1

**Checklist**:
- [ ] Add typing imports
- [ ] Type hint all public methods
- [ ] Type hint all private methods
- [ ] Create py.typed file
- [ ] Run mypy and fix issues
- [ ] Update documentation

---

### 2.3 Add Properties
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
✅ **Breaking**: No - Keep methods working
⬜ **Dependencies**: 2.2

**Checklist**:
- [ ] Add count, buffer_size, etc. as properties
- [ ] **Keep all methods working** (count(), buffer(), etc.)
- [ ] Both property and method access work
- [ ] Add tests for properties
- [ ] Add tests that methods still work
- [ ] Document both access patterns

**Backward Compatibility**: Methods continue to work. Properties provide cleaner alternative for new code.

---

## Sprint 3: Code Quality (Priority: High)

### 2.4 Consolidate Time Conversion
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
⬜ **Breaking**: No
⬜ **Dependencies**: 2.2

**Checklist**:
- [ ] Create `_float_to_timespec()` helper
- [ ] Refactor all time-related methods
- [ ] Add edge case tests
- [ ] Update documentation

---

### 2.5 Improve Error Messages
⬜ **Status**: Not Started
⬜ **Effort**: Medium (2-8 hours)
⬜ **Breaking**: No
⬜ **Dependencies**: 1.2

**Checklist**:
- [ ] Store queue name and mode in instance
- [ ] Update all error messages
- [ ] Add context to errors
- [ ] Add tests that verify messages
- [ ] Update documentation

---

### 3.1 Simplify Validation
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
⬜ **Breaking**: No
⬜ **Dependencies**: 1.2, 2.2

**Checklist**:
- [ ] Create validation helper functions
- [ ] Refactor all validation code
- [ ] Add tests
- [ ] Update documentation

---

### 3.3 Add Logging Support
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
⬜ **Breaking**: No

**Checklist**:
- [ ] Add module-level logger
- [ ] Add logging to lifecycle operations
- [ ] Add logging to add/remove operations
- [ ] Document logging usage
- [ ] Ensure no default output

---

## Sprint 4: Polish (Priority: Medium)

### 3.2 Improve Type Vector Logic
⬜ **Status**: Not Started
⬜ **Effort**: Medium (2-8 hours)
⬜ **Breaking**: No
⬜ **Dependencies**: 2.1, 2.2

**Checklist**:
- [ ] Create dispatch table for type handlers
- [ ] Refactor `__to_vector()`
- [ ] Add support for additional types
- [ ] Add tests
- [ ] Update documentation

---

### 3.4 Improve Documentation
⬜ **Status**: Not Started
⬜ **Effort**: Medium (2-8 hours)
⬜ **Breaking**: No
⬜ **Dependencies**: All previous improvements

**Checklist**:
- [ ] Update all docstrings
- [ ] Create examples/ directory
- [ ] Write example scripts
- [ ] Set up Sphinx documentation
- [ ] Add doctests
- [ ] Update CLAUDE.md

---

### 4.1 Add Unit Tests
⬜ **Status**: Not Started
⬜ **Effort**: X-Large (2+ days)
⬜ **Breaking**: No
⬜ **Dependencies**: All previous improvements

**Checklist**:
- [ ] Set up pytest infrastructure
- [ ] Create test suite structure
- [ ] Write basic operation tests
- [ ] Write vector operation tests
- [ ] Write event handling tests
- [ ] Write error condition tests
- [ ] Write concurrent tests
- [ ] Achieve >80% coverage
- [ ] Update documentation

---

## Future / Optional Improvements

### 4.2 CI/CD Pipeline
⬜ **Status**: Not Started
⬜ **Effort**: Medium (2-8 hours)
⬜ **Dependencies**: 4.1

---

### 4.3 Performance Optimizations
⬜ **Status**: Not Started
⬜ **Effort**: Large (1-2 days)
⬜ **Dependencies**: 4.1

---

### 4.4 Async/Await Support
⬜ **Status**: Not Started
⬜ **Effort**: X-Large (2+ days)
⬜ **Dependencies**: Python 3.7+

---

### 4.5 Type Stubs Package
⬜ **Status**: Not Started
⬜ **Effort**: Small (1-2 hours)
⬜ **Dependencies**: 2.2

---

## Progress Summary

**Total Items**: 15 (11 planned + 4 future)

**Completed**: 0 / 15 (0%)

**In Progress**: 0 / 15 (0%)

**Not Started**: 15 / 15 (100%)

---

## Current Sprint

**Sprint**: 1 - Foundation
**Start Date**: TBD
**End Date**: TBD
**Status**: Not Started

**Sprint Goal**: Establish solid foundation with context managers, exception hierarchy, and remove Python 2 compatibility.

---

## Next Actions

1. Review and approve IMPROVEMENT_PLAN.md
2. Decide on breaking change policy (version bump strategy)
3. Set up development branch
4. Begin Sprint 1, Task 1.1 (Context Manager Support)

---

## Version Planning

**Current**: 0.3.2

**Proposed Roadmap** (All Non-Breaking):
- **0.4.0**: After Sprint 1 (context managers, exception hierarchy, try_remove())
- **0.5.0**: After Sprint 2 (enums with is_valid(), type hints, properties)
- **0.6.0**: After Sprint 3 (time helpers, better errors, logging)
- **0.7.0**: After Sprint 4 (documentation, tests, polish)
- **1.0.0**: Future (when API is considered stable and frozen)

**All versions maintain 100% backward compatibility.**
No breaking changes means we stay in 0.x series until API is declared stable.

---

## Notes

- Each sprint should be completable in 1-2 weeks
- **NO breaking changes allowed** - all improvements are additive
- Maintain CHANGELOG.md throughout development
- All existing production code must continue to work unchanged
- New features added alongside old APIs, never replacing them
- Test both old and new usage patterns

---

Last Updated: 2026-01-25
