import {test,expect} from '@playwright/test';
test('stale worker is described as an observation, without replaying a coding task',async({page})=>{
 await page.goto('/?preview=1&stalerunner=1');
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
 await page.getByRole('textbox',{name:'Coding task'}).fill('Implement a useful E2E feature');
 await page.getByRole('button',{name:'Start task'}).click();
 const observation=page.getByLabel('Task progress observation');
 await expect(observation).toContainText('Worker contact is stale');
 await expect(observation).toContainText('200 seconds');
 await expect(observation).toContainText('does not restart work');
 await page.getByRole('button',{name:'Refresh',exact:true}).click();
 await expect(page.locator('.task-card')).toContainText('1');
 await expect(observation).toContainText('Worker contact is stale');
});
