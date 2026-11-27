(() => {
  const aliases = {
    js: 'javascript', jsx: 'javascript', mjs: 'javascript', cjs: 'javascript',
    ts: 'typescript', tsx: 'typescript', py: 'python', rs: 'rust', sh: 'bash', shell: 'bash', zsh: 'bash',
    yml: 'yaml', md: 'markdown', html: 'xml', htm: 'xml', svg: 'xml', c: 'c', h: 'c', cc: 'cpp', 'c++': 'cpp',
  };
  const configs = {
    plaintext: { keywords: new Set(), literals: new Set(), lineComments: [], blockComments: [], quotes: ['"', "'"] },
    python: { keywords: new Set('and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield'.split(' ')), literals: new Set('True False None'.split(' ')), builtins: new Set('print len range str int float bool list dict set tuple sum min max abs round sorted enumerate zip open isinstance type any all json re'.split(' ')), lineComments: ['#'], blockComments: [], quotes: ['"', "'"], caseSensitive: true },
    javascript: { keywords: new Set('as async await break case catch class const continue debugger default delete do else export extends finally for from function get if implements import in instanceof let new of return set static super switch this throw try typeof var void while with yield'.split(' ')), literals: new Set('true false null undefined NaN Infinity'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'", '`'] },
    typescript: { keywords: new Set('as async await break case catch class const continue debugger default delete do else export extends finally for from function get if implements import in instanceof interface keyof let namespace new of private protected public readonly return set static super switch this throw try type typeof var void while with yield'.split(' ')), literals: new Set('true false null undefined NaN Infinity'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'", '`'] },
    json: { keywords: new Set(), literals: new Set('true false null'.split(' ')), lineComments: [], blockComments: [], quotes: ['"'], property: true },
    sql: { keywords: new Set('select from where and or as distinct join left right inner outer full cross on group by order having limit offset union all insert into values update set delete merge returning show describe desc explain create alter table index view primary key foreign references nulls asc desc case when then else end is not like between exists into'.split(' ')), literals: new Set('true false null'.split(' ')), functions: new Set('abs avg cast ceil coalesce concat count date date_format decode dense_rank floor ifnull json_extract length lower max min now nullif nvl rank replace round row_number substr substring sum to_char to_date trim trunc upper'.split(' ')), lineComments: ['--'], blockComments: ['/*'], quotes: ['"', "'", '`'] },
    bash: { keywords: new Set('case do done elif else esac fi for function if in select then time until while'.split(' ')), literals: new Set('true false'.split(' ')), lineComments: ['#'], blockComments: [], quotes: ['"', "'", '`'] },
    yaml: { keywords: new Set(), literals: new Set('true false null yes no on off'.split(' ')), lineComments: ['#'], blockComments: [], quotes: ['"', "'"] },
    css: { keywords: new Set('important media supports keyframes font-face import'.split(' ')), literals: new Set(), lineComments: [], blockComments: ['/*'], quotes: ['"', "'"] },
    java: { keywords: new Set('abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while'.split(' ')), literals: new Set('true false null'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'"] },
    go: { keywords: new Set('break default func interface select case defer go map struct chan else goto package switch const fallthrough if range type continue for import return var'.split(' ')), literals: new Set('true false nil iota'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'", '`'] },
    rust: { keywords: new Set('as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait type unsafe use where while'.split(' ')), literals: new Set('true false None Some'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'"] },
    c: { keywords: new Set('auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while'.split(' ')), literals: new Set('true false NULL'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'"] },
    cpp: { keywords: new Set('alignas alignof asm auto bool break case catch char class const constexpr continue default delete do double else enum explicit export extern float for friend if inline int long namespace new operator private protected public register reinterpret_cast return short signed sizeof static struct switch template this throw try typedef typename union unsigned using virtual void volatile while'.split(' ')), literals: new Set('true false nullptr'.split(' ')), lineComments: ['//'], blockComments: ['/*'], quotes: ['"', "'"] },
    xml: { keywords: new Set(), literals: new Set(), lineComments: [], blockComments: ['<!--'], quotes: ['"', "'"] },
    markdown: { keywords: new Set(), literals: new Set(), lineComments: [], blockComments: [], quotes: ['"', "'"] },
  };

  function normalizeLanguage(value) {
    const language = String(value || '').trim().toLowerCase().split(/\s+/)[0];
    return aliases[language] || (configs[language] ? language : 'plaintext');
  }

  function detectLanguage(source) {
    const text = (Array.isArray(source) ? source : [source]).map(value => String(value ?? '').trim()).filter(Boolean).join('\n');
    if (!text) return 'plaintext';
    try {
      const value = JSON.parse(text);
      if (value && typeof value === 'object') return 'json';
    } catch (_) {
      if (/^(?:\{|\[)/.test(text) && /"(?:[^"\\]|\\.)*"\s*:/s.test(text)) return 'json';
    }
    const withoutComments = text.replace(/^(?:\s*--[^\n]*\n|\s*\/\*[\s\S]*?\*\/\s*)*/, '').trimStart();
    if (/^(?:select\b|with\b[\s\S]*?\bselect\b|insert\s+into|update\s+\w+\s+set|delete\s+from|create\s+(?:table|view|index)|alter\s+table|drop\s+(?:table|view|index)|merge\s+into|truncate\s+table|show\s+(?:tables|databases|columns)|explain\s+(?:select|with))\b/i.test(withoutComments)) return 'sql';
    if (/^(?:#!.*\bpython\b\s*\n)?(?:\s*(?:async\s+)?def\s+[A-Za-z_]\w*\s*\(|\s*class\s+[A-Za-z_]\w*\b|\s*(?:from\s+[\w.]+\s+import|import\s+[\w.]+)|\s*@\w[\w.]*)/m.test(text)
        || /^\s*(?:if|for|while|elif|try|except|with)\b[^\n]*:\s*(?:#.*)?$/m.test(text)
        || /^\s*(?:print|assert)\s*\(/m.test(text)
        || /^\s*[A-Za-z_]\w*\s*=\s*(?:[-+]?\d|[\[{(]|['"]|True\b|False\b|None\b|[A-Za-z_]\w*\s*\()/m.test(text)
        || /^\s*(?:return|yield|raise|pass)\b/m.test(text)) return 'python';
    return 'plaintext';
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  }

  function span(className, value) {
    return `<span class="syntax-token-${className}">${escapeHtml(value)}</span>`;
  }

  function readString(text, start, quote) {
    const triple = text.startsWith(quote.repeat(3), start);
    const close = triple ? quote.repeat(3) : quote;
    let index = start + close.length;
    while (index < text.length) {
      if (text[index] === '\\') { index += 2; continue; }
      if (text.startsWith(close, index)) return index + close.length;
      index += 1;
    }
    return text.length;
  }

  function readComment(text, start, config) {
    const line = config.lineComments.find(marker => text.startsWith(marker, start));
    if (line) {
      const newline = text.indexOf('\n', start + line.length);
      return newline < 0 ? text.length : newline;
    }
    const block = config.blockComments.find(marker => text.startsWith(marker, start));
    if (block) {
      const close = block === '<!--' ? '-->' : '*/';
      const end = text.indexOf(close, start + block.length);
      return end < 0 ? text.length : end + close.length;
    }
    return -1;
  }

  function highlight(source, language) {
    const text = String(source ?? '');
    const normalized = normalizeLanguage(language);
    const config = configs[normalized];
    let result = '';
    let index = 0;
    while (index < text.length) {
      const commentEnd = readComment(text, index, config);
      if (commentEnd >= 0) { result += span('comment', text.slice(index, commentEnd)); index = commentEnd; continue; }
      const quote = text[index];
      if (config.quotes.includes(quote)) {
        const end = readString(text, index, quote);
        const stringClass = config.property && /^\s*:/.test(text.slice(end)) ? 'property' : 'string';
        result += span(stringClass, text.slice(index, end)); index = end; continue;
      }
      if (normalized === 'python' && text[index] === '@') {
        const decorator = text.slice(index).match(/^@[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*/);
        if (decorator) { result += span('decorator', decorator[0]); index += decorator[0].length; continue; }
      }
      if (normalized === 'sql') {
        const special = text.slice(index).match(/^(?:\{\{[^{}]*\}\}|%[sd]|\?|:[A-Za-z_]\w*|\$\d+)/);
        if (special) { result += span(special[0].startsWith('{{') ? 'var' : 'param', special[0]); index += special[0].length; continue; }
      }
      const number = text.slice(index).match(/^(?:0[xX][\da-fA-F]+|\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?/);
      if (number) { result += span('number', number[0]); index += number[0].length; continue; }
      const word = text.slice(index).match(/^[A-Za-z_$][\w$]*/);
      if (word) {
        const value = word[0];
        const lookup = config.caseSensitive ? value : value.toLowerCase();
        const next = text.slice(index + value.length);
        const isProperty = config.property && /^\s*:/.test(next);
        const isKeyword = config.keywords.has(lookup);
        const isLiteral = config.literals.has(lookup);
        const isBuiltin = config.builtins?.has(lookup) || config.functions?.has(lookup);
        const isFunction = !isKeyword && !isLiteral && /^\s*\(/.test(next);
        result += isProperty ? span('property', value) : isKeyword ? span('keyword', value) : isLiteral ? span('literal', value) : isBuiltin ? span('builtin', value) : isFunction ? span('function', value) : escapeHtml(value);
        index += value.length; continue;
      }
      result += escapeHtml(text[index]);
      index += 1;
    }
    return result || ' ';
  }

  function highlightAuto(source) {
    const language = detectLanguage(source);
    return language === 'plaintext' ? escapeHtml(source) : highlight(source, language);
  }

  window.managerNormalizeLanguage = normalizeLanguage;
  window.managerDetectLanguage = detectLanguage;
  window.managerSyntaxHighlight = highlight;
  window.managerSyntaxHighlightAuto = highlightAuto;
})();
