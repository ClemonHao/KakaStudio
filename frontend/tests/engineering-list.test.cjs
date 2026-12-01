const test=require('node:test');
const assert=require('node:assert/strict');
const list=require('../dist/engineering-list.js');
const rows=[
 {id:'a',name:'海底世界',owner:'Xie',owner_user_id:'xie',theme:'海洋',status:'active',updated_at:'2026-11-28T10:00:00Z',created_at:'2026-11-01T10:00:00Z'},
 {id:'b',name:'品牌宣传',owner:'Admin',owner_user_id:'admin',status:'archived',updated_at:'2026-11-29T10:00:00Z',created_at:'2026-10-01T10:00:00Z'},
 {id:'c',name:'待安排',owner:'',status:'active',updated_at:'2026-11-27T10:00:00Z',created_at:'2026-11-20T10:00:00Z'}
];
test('time sorting uses selected timestamp and direction without mutating source',()=>{
 assert.deepEqual(list.select(rows,{sort:'updated_desc'}).map(x=>x.id),['b','a','c']);
 assert.deepEqual(list.select(rows,{sort:'created_asc'}).map(x=>x.id),['b','a','c']);
 assert.deepEqual(list.select(rows,{sort:'created_desc'}).map(x=>x.id),['c','a','b']);
 assert.deepEqual(rows.map(x=>x.id),['a','b','c']);
});
test('owner sorting keeps unassigned last; filters combine search, user ID and status',()=>{
 assert.deepEqual(list.select(rows,{sort:'owner_asc'}).map(x=>x.id),['b','a','c']);
 assert.deepEqual(list.select(rows,{sort:'owner_desc'}).map(x=>x.id),['a','b','c']);
 assert.deepEqual(list.select(rows,{search:'海洋',owner:'xie',status:'active'}).map(x=>x.id),['a']);
 assert.deepEqual(list.select(rows,{owner:'__unassigned__'}).map(x=>x.id),['c']);
 assert.equal(list.select(rows,{owner:'xie',status:'archived'}).length,0);
});
test('delivery counts only completed projects not yet marked delivered',()=>{
 assert.deepEqual(list.counts([{status:'待审核'},{status:'已完成'},{status:'已完成',delivery_status:'delivered'},{status:'草稿'},{status:'已完成',delivery_status:'pending'}]),{total:5,pending:1,completed:3,delivery:2});
 assert.deepEqual(list.counts([]),{total:0,pending:0,completed:0,delivery:0});
});
