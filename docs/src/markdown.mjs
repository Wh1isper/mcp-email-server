import { createMermaidRenderer } from 'mermaid-isomorphic'
import { visit } from 'unist-util-visit'

const render = createMermaidRenderer()

// Keep published fragments stable even when a heading is translated or reworded.
export function headings() {
  return tree => visit(tree, 'heading', node => {
    const tail = node.children.at(-1)
    const marker = tail?.type === 'text' && tail.value.match(/\s+\{#([^{}\s]+)\}$/)
    if (!marker) return
    tail.value = tail.value.slice(0, marker.index)
    node.data = { hProperties: { id: marker[1] } }
  })
}

export function diagrams() {
  return async tree => {
    const nodes = []
    visit(tree, 'code', node => { if (node.lang === 'mermaid') nodes.push(node) })
    if (!nodes.length) return
    const results = await render(nodes.map(node => node.value), {
      mermaidConfig: {
        theme: 'base', fontFamily: 'Arial, sans-serif', htmlLabels: false,
        flowchart: { nodeSpacing: 22, rankSpacing: 42, wrappingWidth: 155, padding: 9, subGraphTitleMargin: { top: 4, bottom: 12 } },
        themeVariables: {
          primaryColor: '#f9f9fb', primaryTextColor: '#18191b', primaryBorderColor: '#a44423',
          lineColor: '#60646c', clusterBkg: '#f0f0f3', clusterBorder: '#d9d9e0', edgeLabelBackground: '#fcfcfd',
        },
      },
    })
    results.forEach((result, index) => {
      if (result.status === 'rejected') throw result.reason
      Object.assign(nodes[index], { type: 'html', value: `<div class="diagram" tabindex="0">${result.value.svg}</div>` })
    })
  }
}
