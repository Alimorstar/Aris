<template>
  <div ref="editorRef" class="code-editor"></div>
</template>

<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { EditorState } from '@codemirror/state'
import { EditorView, keymap } from '@codemirror/view'
import { defaultKeymap, history, historyKeymap } from '@codemirror/commands'
import { python } from '@codemirror/lang-python'
import { oneDark } from '@codemirror/theme-one-dark'
import { syntaxHighlighting, defaultHighlightStyle } from '@codemirror/language'

const props = defineProps<{
  value: string
  readonly?: boolean
}>()

const emit = defineEmits<{
  change: [value: string]
}>()

const editorRef = ref<HTMLElement | null>(null)
let editorView: EditorView | null = null

onMounted(() => {
  if (!editorRef.value) return

  const startState = EditorState.create({
    doc: props.value,
    extensions: [
      history(),
      keymap.of([...defaultKeymap, ...historyKeymap]),
      python(),
      oneDark,
      syntaxHighlighting(defaultHighlightStyle),
      EditorView.editable.of(!props.readonly),
      EditorState.readOnly.of(props.readonly || false),
      EditorView.updateListener.of(update => {
        if (update.docChanged && !props.readonly) {
          emit('change', update.state.doc.toString())
        }
      }),
      EditorView.theme({
        '&': {
          fontSize: '13px',
          fontFamily: 'var(--font-mono)',
        },
        '.cm-content': {
          minHeight: '200px',
        },
      }),
    ],
  })

  editorView = new EditorView({
    state: startState,
    parent: editorRef.value,
  })
})

watch(
  () => props.value,
  newVal => {
    if (editorView && editorView.state.doc.toString() !== newVal) {
      editorView.dispatch({
        changes: {
          from: 0,
          to: editorView.state.doc.length,
          insert: newVal,
        },
      })
    }
  }
)
</script>

<style>
.code-editor {
  width: 100%;
  min-height: 200px;
}

.code-editor .cm-editor {
  height: 100%;
}

.code-editor .cm-scroller {
  overflow: auto;
}
</style>
