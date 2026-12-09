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
          return {data: {workflow_runs: find(query) ? [{id: 123}] : []}}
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

for (const filter of ['schedule', 'workflow_dispatch', 'in_progress', 'pending', 'queued', 'waiting', 'requested']) {
  test('defers to an existing ' + filter + ' run', async () => {
    const {args, dispatched} = fixture({find: q => q.event === filter || q.status === filter})
    assert.match(await recover(args), /#123/)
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
