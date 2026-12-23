// Run with: node --test tests/test_explorer_frontend.cjs
// Exercise the real explorer event handlers with a small DOM and fake API.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function setup() {
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      innerHTML: '', textContent: '', dataset: {}, scrollTop: 0, scrollLeft: 0,
      clientWidth: 800, clientHeight: 300, classList: {add() {}, remove() {}},
      querySelector() { return null; }, replaceChildren() {}, scrollIntoView() {},
      setAttribute() {},
    });
    return elements.get(id);
  }
  const sections = [
    {id:'s0',kind:'mlph',title:'Playlists',subtype:2,offset:100,size:100,header_len:16,
     item_count:2,count_label:'playlists',first_item_offset:130,first_record_end:60,
     record_header_len:16,fields:[],msdh_fields:[],contents:[]},
    {id:'s1',kind:'mlqh',title:'Play Queue History',subtype:20,offset:200,size:80,
     item_count:1,count_label:'records',first_item_offset:220,first_record_end:50,record_header_len:16,fields:[],msdh_fields:[],contents:[]},
    {id:'s2',kind:'stsh',title:'Cloud Sync State',subtype:23,offset:300,size:96,
     item_count:0,count_label:'items',first_item_offset:null,fields:[{name:'Metadata count',value:'0',first_offset:312,first_length:4}],msdh_fields:[],contents:[]},
    {id:'s3',kind:'mlsh',title:'Podcast Settings',subtype:21,offset:400,size:100,
     item_count:1,count_label:'items',first_item_offset:null,fields:[],msdh_fields:[],contents:[],
     nested_records:[{id:'s3-ms-0',index:0,offset:440,size:60,fields:[{label:'Metadata count',value:'1',offset:12,length:4}],
       children:[{id:'s3-ms-0-m-0',type:800,offset:456,size:44,fields:[{label:'Property list',value:'{"title":"Podcasts"}',offset:16,length:28}]}]}]},
    {id:'s4',kind:'mlrh',title:'Playlist Activity History',subtype:15,offset:500,size:80,
     item_count:2,count_label:'records',first_item_offset:null,fields:[],msdh_fields:[],contents:[],
     nested_records:[
       {id:'s4-mr-0',index:0,offset:532,size:24,fields:[{label:'Timestamp (since 1904)',value:'2026-10-23',offset:8,length:4},
         {label:'Playlist counter (meaning uncertain)',value:'42',offset:12,length:4},{label:'Handler ID',value:'0x1234',offset:16,length:8}],children:[]},
       {id:'s4-mr-1',index:1,offset:556,size:24,fields:[{label:'Handler ID',value:'0x5678',offset:16,length:8}],children:[]} ]},
    {id:'s5',kind:'mlah',title:'Albums',subtype:9,offset:580,size:100,
     item_count:1,count_label:'albums',first_item_offset:null,fields:[],msdh_fields:[],contents:[]},
  ];
  const requests = [];
  const data = {
    '/api/mlqh/index?section=s1': {records:[{index:0,title:'Album query'}]},
    '/api/mlqh/detail?section=s1&index=0': {index:0,title:'Album query',offset:220,size:30,fields:[{label:'Matched track PID',value:'5678',offset:8,length:8}]},
    '/api/playlists/index?section=s0': {records:[{index:0,title:'My playlist'},{index:1,title:'Second playlist'}]},
    '/api/playlists/detail?section=s0&index=1': {index:1,title:'Second playlist',offset:160,size:20,fields:[{label:'Kind',value:'7',offset:12,length:4}]},
    '/api/playlists/detail?section=s0&index=0': {index:0,title:'My playlist',offset:130,size:30,
      fields:[{label:'Playlist PID',value:'1234',offset:8,length:8},{group:'mhoh 102',label:'Payload · hex',value:'01 02 03',offset:16,length:3}]},
    '/api/albums/index?section=s5': {records:[{index:0,title:'Blue Album',children:[{index:0,type:300}]}]},
    '/api/albums/detail?section=s5&index=0': {index:0,title:'Blue Album',offset:600,size:60,
      fields:[{label:'Album ID',value:'42',offset:16,length:4}],
      children:[{index:0,type:300,offset:630,size:30,fields:[{label:'Album name',value:'Blue Album',offset:16,length:14}]}]},
  };
  const context = vm.createContext({
    console, setTimeout, clearTimeout,
    document: {getElementById:element, addEventListener() {}, activeElement:null},
    navigator:{}, matchMedia:() => ({matches:false}),
    getComputedStyle:() => ({paddingLeft:'0',paddingRight:'0',fontSize:'12'}),
    ResizeObserver:class {observe() {}},
    fetch: async url => {
      requests.push(url);
      if (url.startsWith('/api/hex?')) return {ok:true,json:async () => ({bytes:'6d697068',start:130,offset:0,length:4,total:30,space:'body'})};
      return {ok: url in data, json:async () => data[url]};
    },
    $:element, esc:v => String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
    fmt:n => n.toLocaleString('en-US'), mountOverview() {},
  });
  let source = fs.readFileSync(path.join(__dirname,'../app/static/explorer.js'),'utf8');
  source = source.replace(/^import .*?;\s*/, '').replace(/\nboot\(\);\s*$/, '');
  vm.runInContext(source, context, {filename:'explorer.js'});
  context.fixture = {sections,summary:{file:{name:'Library.itl',size:500,mtime:'today'},header:{header_size:32,counts:{sections:3},itunes_version:'12',lib_version:'1',library_pid:'0'},body:{compressed_size:200,decrypted_size:500,crypt_len:0}},artists:[]};
  vm.runInContext('summary=fixture.summary; sections=fixture.sections; artists=fixture.artists; buildNodes(); renderTree()', context);
  const click = dataset => element('tree').onclick({target:{closest:() => ({dataset})}});
  const settle = () => new Promise(resolve => setImmediate(resolve));
  return {context, element, click, settle, requests};
}

test('playlist tree expands, loads records and selects a playlist', async () => {
  const ui = setup();
  assert.match(ui.element('tree').innerHTML, /Play Queue History/);
  assert.match(ui.element('tree').innerHTML, /Cloud Sync State/);
  ui.click({toggle:'s0'});
  await ui.settle();
  assert.doesNotMatch(ui.element('tree').innerHTML, /Playlist Records/);
  assert.match(ui.element('tree').innerHTML, /My playlist/);
  assert.ok(ui.requests.includes('/api/playlists/index?section=s0'));
  ui.click({node:'s0-p-0'});
  await ui.settle();
  assert.match(ui.element('selection').innerHTML, /My playlist/);
  assert.match(ui.element('selection').innerHTML, /miph/);
  assert.match(ui.element('properties').innerHTML, /Playlist PID/);
  assert.match(ui.element('properties').innerHTML, /mhoh 102/);
  assert.match(ui.element('properties').innerHTML, /01 02 03/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s0-p-0&')));
  assert.match(ui.element('tree').innerHTML, /Second playlist/);
  ui.click({node:'s0-p-1'});
  await ui.settle();
  assert.match(ui.element('selection').innerHTML, /Second playlist/);
  assert.match(ui.element('properties').innerHTML, /Kind/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s0-p-1&')));
});

test('stsh displays metadata count when selected', async () => {
  const ui = setup();
  ui.click({node:'s2'});
  await ui.settle();
  assert.match(ui.element('selection').innerHTML, /Cloud Sync State/);
  assert.match(ui.element('properties').innerHTML, /Metadata count/);
});

test('podcast settings show nested records and plist', async () => {
  const ui = setup();
  assert.match(ui.element('tree').innerHTML, /Podcast Settings/);
  ui.click({toggle:'s3'});
  assert.match(ui.element('tree').innerHTML, /msph 1/);
  ui.click({node:'s3-ms-0'});
  await ui.settle();
  assert.match(ui.element('properties').innerHTML, /Metadata count/);
  ui.click({toggle:'s3-ms-0'});
  assert.match(ui.element('tree').innerHTML, /mhoh 800/);
  ui.click({node:'s3-ms-0-m-0'});
  await ui.settle();
  assert.match(ui.element('properties').innerHTML, /Property list/);
  assert.match(ui.element('properties').innerHTML, /Podcasts/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s3-ms-0-m-0&')));
});

test('playlist activity history expands and selects each mprh', async () => {
  const ui = setup();
  assert.match(ui.element('tree').innerHTML, /Playlist Activity History/);
  ui.click({toggle:'s4'});
  assert.match(ui.element('tree').innerHTML, /mprh 1/);
  assert.match(ui.element('tree').innerHTML, /mprh 2/);
  ui.click({node:'s4-mr-0'});
  await ui.settle();
  assert.match(ui.element('selection').innerHTML, /mprh 1/);
  assert.match(ui.element('properties').innerHTML, /Timestamp \(since 1904\)/);
  assert.match(ui.element('properties').innerHTML, /Playlist counter \(meaning uncertain\)/);
  assert.match(ui.element('properties').innerHTML, /0x1234/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s4-mr-0&')));
  ui.click({node:'s4-mr-1'});
  await ui.settle();
  assert.match(ui.element('properties').innerHTML, /0x5678/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s4-mr-1&')));
});

test('albums expand to records and metadata with separate hex nodes', async () => {
  const ui = setup();
  ui.click({toggle:'s5'});
  await ui.settle();
  assert.match(ui.element('tree').innerHTML, /Blue Album/);
  assert.ok(ui.requests.includes('/api/albums/index?section=s5'));
  ui.click({toggle:'s5-al-0'});
  assert.match(ui.element('tree').innerHTML, /mhoh 300/);
  ui.click({node:'s5-al-0-m-0'});
  await ui.settle();
  assert.match(ui.element('properties').innerHTML, /Album name/);
  assert.match(ui.element('properties').innerHTML, /Blue Album/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s5-al-0-m-0&')));
  ui.click({node:'s5-al-0'});
  await ui.settle();
  assert.match(ui.element('selection').innerHTML, /miah/);
  assert.match(ui.element('properties').innerHTML, /Album ID/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s5-al-0&')));
});


test('play queue tree loads and selects a history record', async () => {
  const ui = setup();
  ui.click({toggle:'s1'});
  assert.match(ui.element('tree').innerHTML, /Queue Records/);
  ui.click({toggle:'s1-records'});
  await ui.settle();
  assert.match(ui.element('tree').innerHTML, /Album query/);
  assert.ok(ui.requests.includes('/api/mlqh/index?section=s1'));
  ui.click({node:'s1-q-0'});
  await ui.settle();
  assert.match(ui.element('selection').innerHTML, /miqh/);
  assert.match(ui.element('properties').innerHTML, /Matched track PID/);
  assert.ok(ui.requests.some(url => url.startsWith('/api/hex?node=s1-q-0&')));
});
