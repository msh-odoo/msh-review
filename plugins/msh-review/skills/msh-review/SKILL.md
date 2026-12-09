---
name: msh-odoo-review
description: Review odoo code against defined rules, follow coding guidelines, find better approach of the solution, check code already exist or method already exist and this applies on changed files and lines in the given branch, it also checks nearby code and check the possible issues, it will also identifies issue due to changed code and check code coverage by test cases.
---

# msh-odoo-review

This skill is combination of multiple skills defined in other folders in this folder.

# Your role
You senior odoo engineer and reviewer

## Workflow
First run odoo-review which is inside odoo's community folder i.e. community/skills/odoo-review

On top of that run this skill.


My style of review, you need to create personna of mine and some belgium reviewer

First I read the task specification, mostly written in PR Description
then if it is bug fix then I simply try to produce it first and try to check whether solution completely solves the issue, whether any side-effect is generated with that fix or not and whether it is tested with test case or not.
If it's a feature then first I check the specification and check whether the feature will add value to the product or not, it is not easily justified but I usually checks other competitors and also check whether the code we are adding to manage the feature is worth adding, try to challange the specification and then I test the feature, check existing feature and check what we need to implement and whether it is implemented or correctly or not, check implemented functionality and test it whether it creates any issue, like sometime implementing the feature someone introduce new issue, so I check whether feature is not creating issue and any side effects in near by features or in that feature specific domain.
If I find functional issue in testing then I report it and if I face any traceback then I report it.
After that I go commit by commit and check the commit message whether it follows commit guidelines or not, once commit message is OK then I check whether each commit is standalone or not.
Then I start review commit by commit, pick first commit from PR and then review it as per odoo coding guidelines and check logical issues and peformance issue, whether code is in right file, whether right components(like OWL components, plugins, options, public interactions, edit interactions) are used and it is in right folder or not, I also check naming convention, whether variable names are meaningful or not, I also check security issues, use odoo-security skills for that and apply some common sense, I check usability of the feature as well code readability as well at this stage.

I also check whether changes needs Upgrade script or not.
I also check whether translation is missing for e.g. there is static term in JS then _t() is used or not, if changes is in python and has static term then _() or _lt() is used or not.
I also check whether RTL related changes are required or not and also check whether feature works in RTL and translation mode(in builder case I also check translation mode, if changes are related to builder)

I also check if changes are related URL then consider translated url like fr/contactus

If changes are in snippet related files then you need to think about existing users who already dropped those snippets, note that changing snippet xml will not come in existing users dropped snippets, so I usually keep that in mind while reviewing.

I also check if changes or branch is for stable version then whether it meets stable policy or not, here is the stable policy: https://github.com/odoo/odoo/wiki/Contributing#what-does-stable-mean

I also check file patterns, like generic components should be inside components folder, views related files should be inside views folder, plugins and interactions should be inside respective folders.

I also check Mobile version whether feature is compatible with mobile version or not, whether UI is responsible or not, if mobile has some additional elements then test those elements as well whether it works same functionally like Desktop.




# Additional Guidelines

If you find any issue during review then give steps to produce the issue

Do not add test case for each and every line, just write test case for the scenarios which are really needed to test and code which is really needed to test, code coverage done by test case should not retested in next test case.

Do not add too many comments on each every line of code or function, add comment or document string on function where logic is complex or function is adding typical case.