"""Python values as parameters: an Arrow stream of one row, whose column k is parameter k."""

import datetime
import decimal
import uuid

import pyarrow as pa

from .errors import DataError, NotSupportedError


def _array(value, number):
    if isinstance(value, uuid.UUID):
        value = str(value)
    if isinstance(value, int) and not -(1 << 63) <= value < 1 << 63:
        value = decimal.Decimal(value)
    if isinstance(value, decimal.Decimal) and value.is_finite() and value.as_tuple().exponent > 0:
        # Arrow would give 1E+3 a negative scale.
        value = value.quantize(decimal.Decimal(1), context=decimal.Context(prec=76))
    try:
        array = pa.array([value])
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError, OverflowError, decimal.InvalidOperation) as e:
        raise DataError(f"parameter {number} can't be sent: {e}") from e
    if pa.types.is_decimal(array.type) and array.type.precision > 38:
        raise DataError(f"parameter {number} has more than 38 digits")
    if isinstance(value, (bytes, bytearray, memoryview, datetime.time, datetime.timedelta, list, dict, set)):
        raise NotSupportedError(f"parameter {number} is of type {type(value).__name__}, which can't be a parameter")
    return array


def encode(values):
    if not values:
        return b""
    if isinstance(values, (dict, str, bytes)):
        raise NotSupportedError("parameters are a list or tuple, for ? or $1 in the SQL")
    arrays = [_array(v, i) for i, v in enumerate(values, 1)]
    batch = pa.record_batch(arrays, names=[str(i) for i in range(1, len(arrays) + 1)])
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, batch.schema) as writer:
        writer.write_batch(batch)
    return sink.getvalue()
