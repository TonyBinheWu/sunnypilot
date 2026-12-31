import test from 'node:test';
import assert from 'node:assert/strict';
import {startFacts} from '../src/features/cab/car_facts.js';
import {KNOWN} from '../src/features/cab/i18n.js';

test('only what the car told has a row',()=>{
  assert.deepEqual(startFacts(undefined),{rows:[],weak:false});
  const told={energy:52.34,health:97.5,twelve:{charge:81},tires:{fl:21,fr:22,rl:20},odometer:12345.4};
  assert.deepEqual(startFacts(told).rows,[['剩餘電量','52.3 kWh'],['電池健康度','97.5 %'],['小電瓶電量','81 %'],['胎溫 前','21°  22° C'],['胎溫 後','20°  — C'],['總里程','12,345 km']]);
  assert.deepEqual(startFacts({fuel:38.5,tires:{fl:20,fr:20}},false).rows,[['油箱','10.2 gal'],['胎溫 前','68°  68° F']]);
  assert.equal(startFacts({twelve:{charge:42}}).weak,true);
  assert.deepEqual(startFacts({fuel_share:45.2,tires:{low:18,high:21}}).rows,[['油箱','45 %'],['胎溫','18° – 21° C']]);
  assert.deepEqual(startFacts({fuel:30,fuel_share:45,tires:{low:20,high:20}}).rows,[['油箱','30 L'],['胎溫','20° C']]);
  assert.ok(KNOWN.has('胎溫'));
  assert.deepEqual(startFacts({health:null,energy:'x',tires:{}}).rows,[]);
  for(const [name] of startFacts({...told,fuel:3}).rows)assert.ok(KNOWN.has(name),name);
});
