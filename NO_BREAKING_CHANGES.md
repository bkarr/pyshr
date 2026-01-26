# No Breaking Changes Policy

## Production Code Protection

All improvements to pyshr **MUST** maintain 100% backward compatibility with existing production code.

## What This Means

### ✅ ALLOWED (Additive Changes)

1. **Add new methods** alongside existing ones
   - Example: Add `try_remove()`, keep `remove()`

2. **Add properties** while keeping methods
   - Example: Add `count` property, keep `count()` method

3. **Add type hints**
   - No runtime impact, purely for development tools

4. **Add new exception types** that inherit from existing ones
   - Existing `except ShareException:` continues to catch all

5. **Convert to enums** while maintaining integer compatibility
   - IntEnum is subclass of int
   - Keep `is_valid()` methods working

6. **Add context manager support**
   - New `with` statement support
   - Existing direct usage unchanged

7. **Add logging** (disabled by default)
   - Opt-in only, no output unless configured

8. **Improve error messages**
   - Better messages, same exception types

9. **Internal refactoring**
   - As long as external behavior identical

### ❌ NOT ALLOWED (Breaking Changes)

1. **Remove any public methods**
   - Methods must continue to exist and work

2. **Change return types or values**
   - Example: Can't make `remove()` raise instead of returning `[]`

3. **Remove class attributes or constants**
   - Example: Can't remove `SQMode.is_valid()`

4. **Change method signatures**
   - Can add optional parameters with defaults
   - Can't remove or reorder parameters

5. **Change exception raising behavior**
   - Can't change what exceptions are raised when

6. **Change default behaviors**
   - Everything must work exactly as before

## Implementation Strategy

### Instead of Breaking Changes, Use Additive Approach

#### Example 1: Better Empty Queue Handling

**❌ Breaking (NOT ALLOWED)**:
```python
def remove(self):
    # Change to raise exception on empty
    if empty:
        raise QueueEmptyError()  # BREAKS existing code!
```

**✅ Non-Breaking (CORRECT)**:
```python
def remove(self):
    # Keep existing behavior
    if empty:
        return []  # Existing code expects this

def try_remove(self):
    # Add new method for better API
    if empty:
        return None  # New Pythonic approach
```

#### Example 2: Properties

**❌ Breaking (NOT ALLOWED)**:
```python
# Remove method, only property
@property
def count(self):
    return int(lib.shr_q_count(self.pq[0]))
# q.count() now fails!  # BREAKS existing code!
```

**✅ Non-Breaking (CORRECT)**:
```python
# Keep method working
def count(self):
    """Count of items on queue."""
    return int(lib.shr_q_count(self.pq[0]))

# Add property that calls method
@property
def count(self):
    """Count of items on queue (property access)."""
    return self.count()

# Both work:
# n = q.count()   # Old code - works!
# n = q.count     # New code - works!
```

#### Example 3: Enums

**❌ Breaking (NOT ALLOWED)**:
```python
class SQMode(IntEnum):
    IMMUTABLE = 0
    # ...
    # Remove is_valid() - BREAKS existing code!
```

**✅ Non-Breaking (CORRECT)**:
```python
class SQMode(IntEnum):
    IMMUTABLE = 0
    # ...

    @staticmethod
    def is_valid(mode):
        """Legacy validation (kept for compatibility)."""
        try:
            SQMode(mode)
            return True
        except ValueError:
            return False

# Both work:
# if SQMode.is_valid(mode): ...  # Old code - works!
# if mode in SQMode: ...          # New code - works!
```

## Version Numbering

Since no breaking changes:
- **Patch versions** (0.3.x): Bug fixes
- **Minor versions** (0.4.0, 0.5.0, 0.6.0): New features (all backward compatible)
- **Major version** (1.0.0): Only when API is declared stable/frozen, NOT for breaking changes

## Testing Requirements

Every improvement must include tests that verify:

1. **New functionality works** (test new features)
2. **Old functionality still works** (regression tests)
3. **Both old and new APIs work** (compatibility tests)

Example test structure:
```python
def test_count_method():
    """Test that count() method still works (backward compatibility)."""
    q = SharedQueue('test', SQMode.READWRITE)
    assert q.count() == 0  # Old API must work

def test_count_property():
    """Test that count property works (new feature)."""
    q = SharedQueue('test', SQMode.READWRITE)
    assert q.count == 0  # New API also works
```

## Code Review Checklist

Before merging any improvement, verify:

- [ ] All existing methods still exist and work
- [ ] No changes to existing return values or behaviors
- [ ] No changes to existing exception raising patterns
- [ ] New features are purely additive
- [ ] Tests cover both old and new usage patterns
- [ ] Documentation shows both approaches
- [ ] Production code scenarios tested

## Communication

When documenting new features, always show both approaches:

```python
# Getting queue count

# Traditional approach (still works):
count = queue.count()

# Property approach (also works):
count = queue.count

# Both are valid and will continue to work.
```

## Summary

**Golden Rule**: If existing production code would break, the change is NOT allowed.

All improvements must enhance the library while preserving perfect compatibility with existing users.
