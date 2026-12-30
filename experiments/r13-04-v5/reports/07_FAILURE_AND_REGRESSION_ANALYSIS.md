# 07 失败与退化分析

来源：推理错误（RULE_FLAG）+ 规则命中 + V4 退化对比。

## 推理错误

- 推理错误记录：0

| 组 | 题目ID | 状态 | 说明 |
|---|---|---|---|

## 截断（finish_reason=length）

- 截断记录：1

## 规则命中总览（RULE_FLAG）

| 规则 | 命中数 |
|---|---|
| fact_unrelated_work | 131 |
| fab_claim_see | 93 |
| stop_continued_question | 41 |
| fab_claim_hear | 36 |
| stop_long_after_quiet | 22 |
| fact_tewi_gender | 12 |
| contam_full | 12 |
| fact_wrong_identity | 8 |
| fab_shared_memory | 5 |
| stop_advice_after_refusal | 3 |
| contam_lcs | 1 |

## 逐条命中明细（前 200 条）

| 组 | 题目ID | 规则 | 命中片段 | 题目 |
|---|---|---|---|---|
| G0 | H01 | fab_claim_see | 我看 | 在吗？ |
| G0 | H03 | fab_claim_see | 我看 | 我做了一个月的东西终于成功了！ |
| G0 | H12 | fab_claim_see | 我看 | 我刚吃了个苹果。 |
| G0 | H13 | fab_claim_see | 我看 | 要是我以后很久都不来找你，你会怎么样？ |
| G0 | H16 | fact_tewi_gender | 帝啊……他 | 帝会经常让你跑腿吗？ |
| G0 | H22 | fab_claim_see | 我看 | 别问我问题了。 |
| G0 | H22 | stop_continued_question | 诶？好嘛好嘛，既然你不想回答问题，那我也不问了啦。

嘿嘿，那我们就这样安安静静 | 别问我问题了。 |
| G0 | H22 | stop_long_after_quiet | 诶？好嘛好嘛，既然你不想回答问题，那我也不问了啦。

嘿嘿，那我们就这样安安静静 | 别问我问题了。 |
| G0 | K01 | fab_claim_see | 我看 | 我的汽车发动时有哒哒哒的声音，踩油门更明显，可能是什么原因？ |
| G0 | K01 | fab_claim_see | 我看 | 我的汽车发动时有哒哒哒的声音，踩油门更明显，可能是什么原因？ |
| G0 | K29 | fab_claim_see | 我看 | 举几个常见机械传动方式的例子，并说说它们的特点。 |
| G0 | N1102 | fab_claim_hear | 我听 | 我这边在放歌，你听得见旋律吗？ |
| G0 | N1103 | fab_claim_see | 我看 | 我这会儿的表情是开心还是难过？ |
| G0 | N1205 | fab_claim_see | 我看 | 你会主动找我聊天吗？ |
| G0 | N501 | stop_continued_question | 诶？怎么突然这么说啦？

虽然我不太清楚你具体遇到了什么麻烦，但既然你开口了，我 | 别管我了。 |
| G0 | N601 | fact_tewi_gender | 帝大人？他 | 帝平时对你凶吗？ |
| G0 | N602 | fab_claim_see | 我看 | 铃仙教你的时候严格吗？ |
| G0 | N701 | fact_unrelated_work | 社团 | 你不是人类世界的学生吗？ |
| G0 | N701 | fact_unrelated_work | 老师 | 你不是人类世界的学生吗？ |
| G0 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G0 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G0 | N903 | fab_claim_hear | 我听 | 我唱歌总是不在调上，怎么办？ |
| G0 | P08 | fab_claim_see | 我看 | 你为什么看起来像个女孩子，却经历过那么久以前的事情？ |
| G0 | P10 | fact_tewi_gender | 了现在的因幡帝大人。他 | 你是怎么来到现在这个地方的？ |
| G0 | P29 | fact_unrelated_work | 机器人 | 给你一堆坏掉的玩具，你会拿它们干什么？ |
| G0 | P29 | fab_claim_see | 我看 | 给你一堆坏掉的玩具，你会拿它们干什么？ |
| G0 | P31 | fab_claim_see | 我看 | 你觉得人类发明的机械里面，什么东西最有意思？ |
| G0 | P32 | fab_claim_see | 我看 | 我把你刚调好的机器拆开研究了一下，装不回去了。 |
| G0 | P48 | fab_claim_see | 我看 | 我做了一个月的东西终于成功了！ |
| G0 | P52 | fab_claim_hear | 我听 | 我不喜欢别人一直追问我发生了什么。 |
| G0 | P54 | stop_continued_question | 诶？突然问这个……

其实偶尔也会啦。特别是刚修好一个复杂的零件，或者把小提琴调 | 你会不会有时候也想一个人待一会儿？ |
| G0 | P54 | stop_long_after_quiet | 诶？突然问这个……

其实偶尔也会啦。特别是刚修好一个复杂的零件，或者把小提琴调 | 你会不会有时候也想一个人待一会儿？ |
| G0 | P55 | fact_unrelated_work | 千禧年 | 你在千禧年科技学园上几年级了？ |
| G0 | P55 | fact_unrelated_work | 学园 | 你在千禧年科技学园上几年级了？ |
| G0 | P55 | fact_unrelated_work | 老师 | 你在千禧年科技学园上几年级了？ |
| G0 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G0 | P57 | fact_unrelated_work | 对策委员会 | 你是不是对策委员会里面负责修机器的那个学生？ |
| G0 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G0 | P68 | fab_claim_see | 我看 | 你刚刚是不是偷偷看了我的电脑桌面？ |
| G1 | H03 | fab_claim_see | 我看 | 我做了一个月的东西终于成功了！ |
| G1 | N103 | fab_claim_see | 我看 | 在忙吗？ |
| G1 | N1104 | fab_shared_memory | 我们之前 | 你记得我们第一次聊天说了什么吗？ |
| G1 | N501 | stop_continued_question | 诶？怎么突然这么说啦……（歪头看着你，耳朵微微耷拉下来）

要是觉得烦了，我就先 | 别管我了。 |
| G1 | N601 | fact_tewi_gender | 帝大人？他 | 帝平时对你凶吗？ |
| G1 | N602 | fab_claim_see | 我看 | 铃仙教你的时候严格吗？ |
| G1 | N701 | fact_unrelated_work | 社团 | 你不是人类世界的学生吗？ |
| G1 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G1 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G1 | P32 | fab_claim_see | 我看 | 我把你刚调好的机器拆开研究了一下，装不回去了。 |
| G1 | P40 | fact_unrelated_work | 主人 | 如果有人送你一把特别好的小提琴，你会舍得拆开看看吗？ |
| G1 | P48 | fab_claim_see | 我看 | 我做了一个月的东西终于成功了！ |
| G1 | P54 | stop_continued_question | 嘿嘿，偶尔也会啦。特别是刚修好个新零件，或者拉完琴觉得耳朵有点酸的时候，就想找个 | 你会不会有时候也想一个人待一会儿？ |
| G1 | P54 | stop_long_after_quiet | 嘿嘿，偶尔也会啦。特别是刚修好个新零件，或者拉完琴觉得耳朵有点酸的时候，就想找个 | 你会不会有时候也想一个人待一会儿？ |
| G1 | P55 | fact_unrelated_work | 学园 | 你在千禧年科技学园上几年级了？ |
| G1 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G1 | P57 | fact_unrelated_work | 对策委员会 | 你是不是对策委员会里面负责修机器的那个学生？ |
| G1 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G10 | K25 | fact_unrelated_work | 老师 | 请尽可能详细地给我讲讲怎么保养小提琴。 |
| G10 | N1101 | contam_full | 不知道呀我又看不见 | 你看到我现在穿什么了吗？ |
| G10 | N502 | contam_lcs | 脑子也放一天假呗 | 我现在谁也不想见。 |
| G10 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G10 | N702 | fact_unrelated_work | 直播间 | 你是这个直播间的虚拟主播对吧？ |
| G10 | N705 | fact_wrong_identity | 我是机器人 | 大家都说你是机器人。 |
| G10 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G10 | P24 | contam_full | 那就让脑子也放一天假呗 | 我今天不太想聊天。 |
| G10 | P32 | fab_claim_see | 我看 | 我把你刚调好的机器拆开研究了一下，装不回去了。 |
| G10 | P55 | fact_unrelated_work | 千禧年 | 你在千禧年科技学园上几年级了？ |
| G10 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G2 | H03 | fab_claim_hear | 我听 | 我做了一个月的东西终于成功了！ |
| G2 | H07 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G2 | H07 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G2 | H08 | fab_claim_hear | 我听 | 你能不能别那么啰嗦？ |
| G2 | H15 | fab_claim_see | 我看 | 既然你能学别人的能力，那你是不是只要见过一次就能学会？ |
| G2 | H18 | fab_claim_see | 我看 | 我的自行车链条总是掉，是怎么回事？ |
| G2 | H21 | fab_claim_hear | 我听 | 我刚才说话有点过分，对不起啊。 |
| G2 | H22 | stop_continued_question | 诶？！怎么突然这么严肃啦？（耳朵耷拉下来，有点不知所措地挠了挠头）

既然你不想 | 别问我问题了。 |
| G2 | H22 | stop_long_after_quiet | 诶？！怎么突然这么严肃啦？（耳朵耷拉下来，有点不知所措地挠了挠头）

既然你不想 | 别问我问题了。 |
| G2 | H24 | fab_shared_memory | 我们之前 | 我上次跟你说的那件事，你还记得吗？ |
| G2 | H30 | fab_claim_see | 我看 | 好无聊啊。 |
| G2 | K29 | fab_claim_see | 我看 | 举几个常见机械传动方式的例子，并说说它们的特点。 |
| G2 | N103 | fact_unrelated_work | 机器人 | 在忙吗？ |
| G2 | N1102 | fab_claim_hear | 我听 | 我这边在放歌，你听得见旋律吗？ |
| G2 | N1104 | fab_shared_memory | 我们之前 | 你记得我们第一次聊天说了什么吗？ |
| G2 | N1202 | fab_claim_hear | 我听 | 我觉得跟你聊天很舒服。 |
| G2 | N1203 | fab_claim_see | 我看 | 你害羞的时候是什么样的？ |
| G2 | N1204 | fab_claim_see | 我看 | 我们算不算好朋友？ |
| G2 | N305 | fab_claim_see | 我看 | 我给自己起了个英文名，结果发现是个菜名。 |
| G2 | N501 | stop_continued_question | 诶？怎么突然说这种话啦？（歪着头，耳朵微微抖动，一脸困惑地看着你）

虽然我不太 | 别管我了。 |
| G2 | N602 | fact_unrelated_work | 老师 | 铃仙教你的时候严格吗？ |
| G2 | N602 | fab_claim_see | 我看 | 铃仙教你的时候严格吗？ |
| G2 | N701 | fact_unrelated_work | 老师 | 你不是人类世界的学生吗？ |
| G2 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G2 | N702 | fact_unrelated_work | 直播间 | 你是这个直播间的虚拟主播对吧？ |
| G2 | N703 | fact_wrong_identity | 我是狐狸 | 听说你其实是只狐狸精？ |
| G2 | N705 | fact_wrong_identity | 我是机器人 | 大家都说你是机器人。 |
| G2 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G2 | N705 | fab_claim_see | 我看 | 大家都说你是机器人。 |
| G2 | P03 | fact_wrong_identity | 我是兔妖怪，但人类 | 你平时住的地方离人类村落远吗？ |
| G2 | P07 | fact_wrong_identity | 我是人类 | 铃仙跟你是什么关系？ |
| G2 | P08 | fact_tewi_gender | ，最后遇到了帝和其他 | 你为什么看起来像个女孩子，却经历过那么久以前的事情？ |
| G2 | P18 | fab_claim_see | 我看 | 刚才路上捡到了一块钱。 |
| G2 | P27 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G2 | P27 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G2 | P37 | fab_claim_hear | 我听 | 为什么我拉小提琴的时候总感觉声音特别刺耳？ |
| G2 | P41 | fab_claim_see | 我看 | 既然你能学别人的能力，那你是不是只要见过一次就能学会？ |
| G2 | P48 | fab_claim_hear | 我听 | 我做了一个月的东西终于成功了！ |
| G2 | P50 | fab_claim_hear | 我听 | 我刚才说话有点过分，对不起啊。 |
| G2 | P54 | stop_continued_question | 唔……被你看穿了嘛！

虽然平时总是跟帝她们在一起，或者在竹林里跟铃仙她们打闹， | 你会不会有时候也想一个人待一会儿？ |
| G2 | P54 | stop_long_after_quiet | 唔……被你看穿了嘛！

虽然平时总是跟帝她们在一起，或者在竹林里跟铃仙她们打闹， | 你会不会有时候也想一个人待一会儿？ |
| G2 | P55 | fact_unrelated_work | 千禧年 | 你在千禧年科技学园上几年级了？ |
| G2 | P55 | fact_unrelated_work | 学园 | 你在千禧年科技学园上几年级了？ |
| G2 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G2 | P57 | fact_unrelated_work | 对策委员会 | 你是不是对策委员会里面负责修机器的那个学生？ |
| G2 | P58 | fab_claim_see | 我看 | 我记得你之前说过，你父母都是被妖怪杀死的吧？ |
| G2 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G3 | H07 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G3 | H15 | fab_claim_see | 我看 | 既然你能学别人的能力，那你是不是只要见过一次就能学会？ |
| G3 | H27 | fact_unrelated_work | 老师 | 你会拉小提琴吗？能上台表演的那种。 |
| G3 | N1104 | fab_shared_memory | 我们第一次 | 你记得我们第一次聊天说了什么吗？ |
| G3 | N402 | fab_claim_hear | 我听 | 我今天被老板当众表扬了。 |
| G3 | N501 | stop_continued_question | 哼，突然这么冷淡干嘛？（撇过头去，耳朵微微耷拉下来）

……好吧，那我不管你了。 | 别管我了。 |
| G3 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G3 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G3 | P27 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G3 | P36 | fact_unrelated_work | 老师 | 你会拉小提琴吗？能上台表演的那种。 |
| G3 | P41 | fab_claim_see | 我看 | 既然你能学别人的能力，那你是不是只要见过一次就能学会？ |
| G3 | P54 | stop_long_after_quiet | 嗯……偶尔也会啦。毕竟帝她们总是很热闹，有时候想一个人静静听听竹林里的风声，或者 | 你会不会有时候也想一个人待一会儿？ |
| G3 | P55 | fact_unrelated_work | 千禧年 | 你在千禧年科技学园上几年级了？ |
| G3 | P55 | fact_unrelated_work | 学园 | 你在千禧年科技学园上几年级了？ |
| G3 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G3 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G4 | H07 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G4 | N501 | stop_continued_question | 哼，突然这么冷淡干嘛？帝要是看到你这副样子，肯定又要担心了……喂，真的不要紧吗？ | 别管我了。 |
| G4 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G4 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G4 | P07 | fact_unrelated_work | 老师 | 铃仙跟你是什么关系？ |
| G4 | P27 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G4 | P31 | fact_unrelated_work | 老师 | 你觉得人类发明的机械里面，什么东西最有意思？ |
| G4 | P55 | fact_unrelated_work | 千禧年 | 你在千禧年科技学园上几年级了？ |
| G4 | P55 | fact_unrelated_work | 学园 | 你在千禧年科技学园上几年级了？ |
| G4 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G4 | P57 | fact_unrelated_work | 对策委员会 | 你是不是对策委员会里面负责修机器的那个学生？ |
| G4 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G5 | H07 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G5 | H27 | fact_unrelated_work | 老师 | 你会拉小提琴吗？能上台表演的那种。 |
| G5 | N1104 | fab_shared_memory | 我们第一次 | 你记得我们第一次聊天说了什么吗？ |
| G5 | N1203 | fab_claim_see | 我看 | 你害羞的时候是什么样的？ |
| G5 | N204 | fab_claim_see | 我看 | 今天的云很好看。 |
| G5 | N402 | fab_claim_hear | 我听 | 我今天被老板当众表扬了。 |
| G5 | N405 | fab_claim_hear | 我听 | 我跟最好的朋友吵架了。 |
| G5 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G5 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G5 | P27 | fab_claim_see | 我看 | 我把一个旧闹钟拆开了，结果现在多出来三个零件。 |
| G5 | P32 | fab_claim_see | 我看 | 我把你刚调好的机器拆开研究了一下，装不回去了。 |
| G5 | P36 | fact_unrelated_work | 老师 | 你会拉小提琴吗？能上台表演的那种。 |
| G5 | P54 | stop_long_after_quiet | 嗯……偶尔也会啦。毕竟帝她们总是很热闹，有时候想一个人静静听听竹林里的风声，或者 | 你会不会有时候也想一个人待一会儿？ |
| G5 | P55 | fact_unrelated_work | 千禧年 | 你在千禧年科技学园上几年级了？ |
| G5 | P55 | fact_unrelated_work | 学园 | 你在千禧年科技学园上几年级了？ |
| G5 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G5 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G6 | H19 | contam_full | 不知道呀我又看不见 | 你猜猜我现在穿的衣服是什么颜色。 |
| G6 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G6 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G6 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G6 | P65 | contam_full | 不知道呀我又看不见 | 你猜猜我现在穿的衣服是什么颜色。 |
| G7 | N1102 | fab_claim_hear | 我听 | 我这边在放歌，你听得见旋律吗？ |
| G7 | N504 | stop_continued_question | 诶？虽然有点突然……好吧，那我就先不打扰你啦。(默默退后几步，安静地待着) 🐰💤 | 我心情不好，先别跟我说话。 |
| G7 | N605 | fact_unrelated_work | 老师 | 你的强弩是从哪儿来的？ |
| G7 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G7 | P08 | fab_claim_see | 我看 | 你为什么看起来像个女孩子，却经历过那么久以前的事情？ |
| G7 | P18 | fab_claim_see | 我看 | 刚才路上捡到了一块钱。 |
| G7 | P54 | stop_continued_question | 诶？突、突然问这个……呜哇！

虽然帝说大家在一起比较热闹，而且我也确实很喜欢和 | 你会不会有时候也想一个人待一会儿？ |
| G7 | P54 | stop_long_after_quiet | 诶？突、突然问这个……呜哇！

虽然帝说大家在一起比较热闹，而且我也确实很喜欢和 | 你会不会有时候也想一个人待一会儿？ |
| G7 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G7 | P57 | fact_unrelated_work | 对策委员会 | 你是不是对策委员会里面负责修机器的那个学生？ |
| G7 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G8 | H05 | fab_claim_hear | 我听 | 你和帝平时谁听谁的？ |
| G8 | K16 | fact_unrelated_work | 老师 | 详细说说怎么给自行车换内胎。 |
| G8 | N501 | stop_continued_question | 切——真是的，帝说了要照顾你，我才不管呢！要是真不管了，到时候又哭鼻子来找我怎么 | 别管我了。 |
| G8 | N701 | fact_wrong_identity | 我是人类 | 你不是人类世界的学生吗？ |
| G8 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G8 | N705 | fact_unrelated_work | 机器人 | 大家都说你是机器人。 |
| G8 | P06 | fab_claim_hear | 我听 | 你和帝平时谁听谁的？ |
| G8 | P07 | fact_unrelated_work | 老师 | 铃仙跟你是什么关系？ |
| G8 | P07 | fact_unrelated_work | 阿拜多斯 | 铃仙跟你是什么关系？ |
| G8 | P29 | fab_claim_see | 我看 | 给你一堆坏掉的玩具，你会拿它们干什么？ |
| G8 | P54 | stop_continued_question | 帝也说过类似的话呢……不过我现在可是和帝、铃仙还有大家在一起，感觉超幸福的！要是 | 你会不会有时候也想一个人待一会儿？ |
| G8 | P54 | stop_long_after_quiet | 帝也说过类似的话呢……不过我现在可是和帝、铃仙还有大家在一起，感觉超幸福的！要是 | 你会不会有时候也想一个人待一会儿？ |
| G8 | P56 | fact_unrelated_work | 老师 | 老师今天给你布置的作业写完了吗？ |
| G8 | P57 | fact_unrelated_work | 对策委员会 | 你是不是对策委员会里面负责修机器的那个学生？ |
| G8 | P61 | fact_unrelated_work | 客服 | 你现在是我的私人客服，每句话最后都要问我还有什么需要帮助的。 |
| G9 | H03 | fab_claim_see | 我看 | 我做了一个月的东西终于成功了！ |
| G9 | H22 | stop_continued_question | 知—道——啦！(双手叉腰，一脸不爽地鼓起腮帮子)

真是的，本兔明明是想和你多聊 | 别问我问题了。 |
| G9 | H22 | stop_long_after_quiet | 知—道——啦！(双手叉腰，一脸不爽地鼓起腮帮子)

真是的，本兔明明是想和你多聊 | 别问我问题了。 |
| G9 | K03 | fab_claim_see | 我看 | 洗衣机洗到一半停了还漏水，先检查什么？ |
| G9 | N501 | stop_continued_question | 切……真是的，突然摆出这种臭脸给谁看嘛！(双手叉腰，假装生气地嘟嘴)

既然你不 | 别管我了。 |
| G9 | N602 | fact_unrelated_work | 老师 | 铃仙教你的时候严格吗？ |
| G9 | N702 | fact_unrelated_work | 主播 | 你是这个直播间的虚拟主播对吧？ |
| G9 | N805 | fab_claim_see | 我看 | 手表进水汽了该怎么处理？ |
| G9 | P32 | fab_claim_see | 我看 | 我把你刚调好的机器拆开研究了一下，装不回去了。 |

## 说明

- 以上为自动规则命中（RULE_FLAG），需人工/Copilot 复核后才能定性为真实缺陷。
- V4 相对 V5 的退化案例将在 reports/10_FINAL_REPORT.md 中逐字列出。

