const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../frontend/static/html/receptionist.html'),'utf8');
const script=html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
function setup(post) {
  let options;
  vm.runInNewContext(script, {URL,URLSearchParams,sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},axios:{defaults:{headers:{common:{}}},post},window:{location:{origin:'http://localhost'}},localStorage:{getItem:()=> 'test'},performance,Vue:{createApp:o=>{options=o;return {mount(){}};}}});
  const app=options.data();
  for(const [key,fn] of Object.entries(options.methods)) app[key]=fn.bind(app);
  for(const [key,fn] of Object.entries(options.computed)) Object.defineProperty(app,key,{get:()=>fn.call(app)});
  app.$nextTick=fn=>fn();app.$refs={};app.businessId=1;
  app.managingBot={id:2,name:'Unsaved name',tone:'FORMAL',greeting:''};
  return app;
}
test('preview sends unsaved settings and bounded history to isolated endpoint',async()=>{
 let sent;
 const app=setup(async(...args)=>{sent=args;return {data:{reply:'Good day.',tone:'FORMAL',ai:{status:'ok'}}};});
 app.sandboxMessages=Array.from({length:12},()=>({role:'bot',text:'Earlier'}));app.sandboxInput='hello';
 await app.sendSandboxMessage();
 assert.equal(sent[0],'/api/receptionist/businesses/1/sandbox/');
 assert.equal(sent[1].tone,'FORMAL');assert.equal(sent[1].name,'Unsaved name');assert.equal(sent[1].history.length,8);
 assert.equal(app.sandboxMessages.at(-1).text,'Good day.');assert.equal(app.sandboxSending,false);
});
test('reset discards a pending response and duplicate sends are blocked',async()=>{
 let resolve,calls=0;
 const app=setup(()=>{calls++;return new Promise(r=>resolve=r);});
 app.sandboxInput='hey';const pending=app.sendSandboxMessage();
 app.sandboxInput='again';await app.sendSandboxMessage();assert.equal(calls,1);
 app.resetSandbox();resolve({data:{reply:'Old answer',tone:'FORMAL'}});await pending;
 assert.equal(app.sandboxMessages.length,0);assert.equal(app.sandboxSending,false);
});
test('empty replies show error and preserve input instead of blank bubbles',async()=>{
 const app=setup(async()=>({data:{reply:''}}));app.sandboxInput='hello';
 await app.sendSandboxMessage();assert.equal(app.sandboxMessages.length,0);assert.equal(app.sandboxInput,'hello');assert.ok(app.sandboxError);
});

test('follow-up views exclude closed leads and combine with stage filters',()=>{
 const app=setup();
 app.leads=[{id:1,status:'NEW',follow_up_at:'2000-01-01'}, {id:2,status:'WON',follow_up_at:'2000-01-01'}, {id:3,status:'CONTACTED',follow_up_at:null}, {id:4,status:'NEW',follow_up_at:'2099-01-01'}];
 app.pipelineFollowUpFilter='overdue';assert.equal(app.filteredLeadsTable.length,1);assert.equal(app.filteredLeadsTable[0].id,1);
 app.pipelineFollowUpFilter='unscheduled';assert.equal(app.filteredLeadsTable[0].id,3);
 app.pipelineStageFilter='NEW';assert.equal(app.filteredLeadsTable.length,0);
 app.resetLeadFilters();assert.equal(app.filteredLeadsTable.length,4);
});
test('lead sorting uses numeric values without reordering stored data',()=>{
 const app=setup();app.leads=[{id:1,status:'NEW',estimated_value:'20.00'},{id:2,status:'NEW',estimated_value:'100.00'}];
 app.pipelineSort='value';assert.equal(app.filteredLeadsTable[0].id,2);assert.equal(app.leads[0].id,1);
});
test('business search and unsaved bot indicator reflect current inputs',()=>{
 const app=setup();app.overview={businesses:[{name:'Plumbing'},{name:'Dental'}]};app.overviewSearch='DENT';assert.equal(app.filteredOverviewBusinesses[0].name,'Dental');
 app.managingBotRef={...app.managingBot};assert.equal(app.botHasUnsavedChanges,false);app.managingBot.name='Changed';assert.equal(app.botHasUnsavedChanges,true);
});
test('knowledge and chatbot links open the named business workspace',()=>{
 const app=setup();let changes=0;app.onBusinessChange=()=>changes++;
 app.openKnowledgeBase({id:22});assert.equal(app.businessId,22);assert.equal(app.page,'knowledge');assert.equal(app.kbViewMode,'detail');assert.equal(app.isBusinessLibrary,false);
 app.openChatbotManager({id:33});assert.equal(app.businessId,33);assert.equal(app.page,'chatbot');assert.equal(app.chatbotViewMode,'list');assert.equal(changes,2);
 app.chatbotViewMode='grid';assert.equal(app.isBusinessLibrary,true);
});
