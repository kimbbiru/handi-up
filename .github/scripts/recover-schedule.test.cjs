const test = require('node:test')
const assert = require('node:assert/strict')
const recover = require('./recover-schedule.cjs')

function fixture({active = true, find = () => undefined} = {}) {
  const dispatched = []
  const queries = []
  return {
    dispatched, queries,
    args: {
      repo: {owner: 'example', repo: 'archive'}, branch: 'main', due: true,
      dryRun: false, now: Date.parse('2026-12-08T04:54:00Z'),
      actions: {
        getWorkflow: async () => ({data: {state: active ? 'active' : 'disabled_manually'}}),
        listWorkflowRuns: async query => {
          queries.push(query)
          return {data: {workflow_runs: find(query) || []}}
        },
        createWorkflowDispatch: async input => dispatched.push(input)
      }
    }
  }
}

test('dispatches only the recovery mode for an uncovered slot', async () => {
  const {args, queries, dispatched} = fixture()
  await recover(args)
  assert.equal(queries[0].created, '>=2026-12-08T04:09:00.000Z')
  assert.ok(queries.every(q => q.branch === 'main' && q.workflow_id === 'refresh.yml'))
  assert.deepEqual(dispatched, [{...args.repo, workflow_id: 'refresh.yml', ref: 'main', inputs: {recover_schedule: true}}])
})

for (const event of ['schedule', 'workflow_dispatch']) {
  test('defers to a recent ' + event, async () => {
    const {args, dispatched} = fixture({find: q => q.created && q.event === event && [{id: 123}]})
    assert.match(await recover(args), /#123/)
    assert.equal(dispatched.length, 0)
  })
}

test('queues one recovery behind an old push and an unrelated manual run', async () => {
  const {args, dispatched} = fixture({find: q => q.status && [{id: 123, display_title: 'Manual collection'}]})
  await recover(args)
  assert.equal(dispatched.length, 1)
})

for (const status of ['in_progress', 'pending', 'queued', 'waiting', 'requested']) {
  test('recognizes an older recovery in ' + status + ' even on the second page', async () => {
    const {args, dispatched} = fixture({find: q => q.status === status && q.event === 'workflow_dispatch' &&
      (q.page === 1 ? Array.from({length: 100}, () => ({display_title: 'Manual collection'})) :
        [{id: 321, display_title: 'Scheduled collection recovery'}])})
    assert.match(await recover(args), /#321/)
    assert.equal(dispatched.length, 0)
  })
}

test('manual inspection, disabled workflow and an empty collection plan do not dispatch', async () => {
  for (const overrides of [{dryRun: true}, {due: false}, {}]) {
    const {args, dispatched} = fixture({active: Object.keys(overrides).length > 0})
    await recover({...args, ...overrides})
    assert.equal(dispatched.length, 0)
  }
})

test('a failed API read leaves recovery for the next diagnostic', async () => {
  const {args, dispatched} = fixture()
  args.actions.listWorkflowRuns = async () => { throw Error('service unavailable') }
  await assert.rejects(recover(args), /service unavailable/)
  assert.equal(dispatched.length, 0)
})
