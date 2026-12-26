import {test} from 'node:test'
import assert from 'node:assert/strict'
import {circleSegments, maxVertices} from '../features/viewer/ifc/mesh.js'
import {Camera} from '../features/viewer/camera.js'

test('viewer geometry limits are defined', () => {
  assert.equal(circleSegments, 160)
  assert.equal(maxVertices, 8_000_000)
})

test('camera navigation does not mutate source geometry metadata', () => {
  const items = [
    {id: 1, box: [[0, 0, 0], [2, 1, 3]]},
    {id: 2, box: [[-1, 0, 0], [0, 1, 2]]},
  ]
  const before = JSON.stringify(items)
  const camera = new Camera(items)
  camera.fit(items)
  for (const name of ['Iso', 'Top', 'Right', 'Front']) {
    camera.view(name)
    camera.pan(12, 18)
    camera.zoom(0.8)
    camera.rotate(3, 2)
  }
  assert.equal(JSON.stringify(items), before)
})
