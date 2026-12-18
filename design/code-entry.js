// Bundle as a classic script for file:// and Tauri (build.mjs).
import { EditorView, keymap, lineNumbers, highlightActiveLine, drawSelection } from '@codemirror/view';
import { python } from '@codemirror/lang-python';
import { syntaxHighlighting, HighlightStyle, bracketMatching, indentUnit } from '@codemirror/language';
import { tags } from '@lezer/highlight';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import {
  closeBrackets,
  closeBracketsKeymap,
  autocompletion,
  completionKeymap,
} from '@codemirror/autocomplete';
const ink = HighlightStyle.define([
  { tag: [tags.keyword, tags.operatorKeyword], color: 'var(--accent)', fontWeight: '750' },
  { tag: [tags.string, tags.number, tags.bool], color: 'var(--muted)' },
  { tag: tags.comment, color: 'var(--quiet)', fontStyle: 'italic' },
]);
window.pythonEditor = (parent, doc, change, readOnly = false) =>
  new EditorView({
    parent,
    doc,
    extensions: [
      python(),
      lineNumbers(),
      drawSelection(),
      highlightActiveLine(),
      history(),
      indentUnit.of('    '),
      keymap.of([
        ...closeBracketsKeymap,
        ...completionKeymap,
        ...defaultKeymap,
        ...historyKeymap,
        indentWithTab,
      ]),
      bracketMatching(),
      syntaxHighlighting(ink),
      closeBrackets(),
      autocompletion(),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({ 'aria-label': 'Python 代码' }),
      EditorView.editable.of(!readOnly),
      EditorView.updateListener.of((update) => {
        if (update.docChanged) change(update.state.doc.toString());
      }),
    ],
  });
