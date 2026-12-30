// See-through copies of shared materials: one vehicle can fade while the others with the same paint stay solid.
export function createFader(order=null){
  const spare=new Map(),all=new Set();
  function restore(node){
    node.traverse(part=>{
      const solid=part.userData.solid;if(!solid)return;
      if(!spare.has(solid.material))spare.set(solid.material,[]);
      spare.get(solid.material).push(part.material);
      part.material=solid.material;part.renderOrder=solid.renderOrder;delete part.userData.solid;
    });
  }
  /** Call restore first, before anything else looks at the materials. */
  function apply(node,opacity){
    if(!(opacity<1))return;
    node.traverse(part=>{
      const material=part.material;if(!material||Array.isArray(material)||part.userData.solid)return;
      let copy=spare.get(material)?.pop();
      if(!copy){copy=material.clone();copy.transparent=true;all.add(copy);}
      copy.opacity=material.opacity*Math.max(0,opacity);
      part.userData.solid={material,renderOrder:part.renderOrder};
      part.material=copy;if(order!==null)part.renderOrder=order;
    });
  }
  return {apply,restore,dispose(){for(const m of all)m.dispose();all.clear();spare.clear();}};
}
