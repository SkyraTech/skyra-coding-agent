import {test,expect} from '@playwright/test';

test('details width is keyboard adjustable and remembered without expanding the original request',async({page})=>{
  await page.goto('/?preview=1');
  await page.getByRole('button',{name:'View task and changes',exact:true}).click();
  const panel=page.getByRole('complementary',{name:'Task details panel'});
  const resize=page.getByRole('separator',{name:'Resize details panel'});
  await expect(resize).toHaveAttribute('aria-valuenow','640');
  await resize.focus();await page.keyboard.press('ArrowLeft');
  await expect(resize).toHaveAttribute('aria-valuenow','660');
  await expect(page.locator('.task-metadata')).not.toHaveAttribute('open','');
  await expect(panel.getByRole('tab',{name:'Application',exact:true})).toBeInViewport();
  await page.reload();
  await page.getByRole('button',{name:'View task and changes',exact:true}).click();
  await expect(resize).toHaveAttribute('aria-valuenow','660');
  await resize.focus();await page.keyboard.press('End');
  expect(Number(await resize.getAttribute('aria-valuenow'))).toBeLessThanOrEqual(928);
  await page.screenshot({path:'../../.runtime/details-layout-wide.png'});
  await page.getByRole('button',{name:'Close details panel'}).click();
  await expect(page.getByRole('button',{name:'Inspector details'})).toBeFocused();
});

test('resizing the details panel retains the visible conversation record',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  const scroll=page.locator('.conversation-scroll');
  await expect(page.locator('.message')).toHaveCount(20);
  await scroll.evaluate(el=>{el.scrollTop=200;});
  const anchor=await scroll.evaluate(el=>{
    const top=el.getBoundingClientRect().top;
    const row=Array.from(el.querySelectorAll<HTMLElement>('[data-message-id]')).find(row=>row.getBoundingClientRect().height>0&&row.getBoundingClientRect().bottom>top)!;
    return {id:row.dataset.messageId,offset:row.getBoundingClientRect().top-top};
  });
  await page.getByRole('button',{name:'Inspector details'}).click();
  const resize=page.getByRole('separator',{name:'Resize details panel'});
  await resize.focus();await page.keyboard.press('End');
  await expect.poll(()=>scroll.evaluate((el,anchor)=>{
    const row=el.querySelector<HTMLElement>(`[data-message-id="${anchor.id}"]`)!;
    return Math.abs(row.getBoundingClientRect().top-el.getBoundingClientRect().top-anchor.offset);
  },anchor)).toBeLessThan(2);
});

test('compact details keep tabs and closing action visible',async({page})=>{
  await page.setViewportSize({width:760,height:700});
  await page.goto('/?preview=1');
  await page.getByRole('button',{name:'View task and changes',exact:true}).click();
  await expect(page.getByRole('button',{name:'Close details panel'})).toBeInViewport();
  await expect(page.getByRole('tab',{name:'Application',exact:true})).toBeInViewport();
  await expect(page.getByRole('separator',{name:'Resize details panel'})).toHaveCount(0);
  expect(await page.locator('.inspector').evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
  await page.screenshot({path:'../../.runtime/details-layout-compact.png'});
});
