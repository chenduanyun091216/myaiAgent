(function (root, factory) {
  // Swagger UI 5.32.0 parses JSON-looking multipart strings without checking the field schema.
  const parseSwaggerFormValue = factory();
  root.__jxaiSwaggerFormValue = parseSwaggerFormValue;
  if (typeof module === 'object' && module.exports) module.exports = parseSwaggerFormValue;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  function hasStringType(schema) {
    if (!schema || typeof schema !== 'object') return false;
    if (schema.type === 'string' || Array.isArray(schema.type) && schema.type.includes('string')) return true;
    return ['allOf', 'anyOf', 'oneOf'].some(key =>
      Array.isArray(schema[key]) && schema[key].some(hasStringType));
  }

  return function parseSwaggerFormValue(value, schema) {
    if (hasStringType(schema) || typeof value !== 'string') return value;
    try {
      return JSON.parse(value);
    } catch (_) {
      return value;
    }
  };
}));
