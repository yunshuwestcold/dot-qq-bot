import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from importlib.util import spec_from_file_location,module_from_spec

from dotbot.model import (
    PROVIDERS, MODEL_ENV_VARS, ModelError, ModelAdapter,
    read_model_config, create_model, validate_base,
)
from test_transport import Session,Response

CHAT={"choices":[{"message":{"content":"可见回答","reasoning_content":"NOT VISIBLE","tool_calls":[{"function":{"name":"ignored"}}]}}]}
EXPECTED={
    "openai":"https://api.openai.com/v1/responses",
    "deepseek":"https://api.deepseek.com/chat/completions",
    "qwen":"https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
    "kimi":"https://api.moonshot.cn/v1/chat/completions",
    "glm":"https://open.bigmodel.cn/api/paas/v4/chat/completions",
    "gemini":"https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "siliconflow":"https://api.siliconflow.cn/v1/chat/completions",
    "anthropic":"https://api.anthropic.com/v1/messages",
    "ark":"https://ark.cn-beijing.volces.com/api/v3/chat/completions",
    "openrouter":"https://openrouter.ai/api/v1/chat/completions",
    "custom":"https://api.operator-owned.net/v1/chat/completions",
}
RESPONSES={"output":[{"type":"reasoning","summary":[{"text":"NOT VISIBLE"}]},{"type":"message","content":[{"type":"output_text","text":"可见回答"}]}]}
ANTHROPIC={"content":[{"type":"thinking","thinking":"NOT VISIBLE"},{"type":"text","text":"可见回答"}]}
EXPLICIT_MODELS={"ark":"ep-explicit-id","openrouter":"provider/model-name","custom":"configured-model"}

def fixture(provider):
    env={p.key_var:"fake-key-"+name for name,p in PROVIDERS.items()}
    env["MODEL_PROVIDER"]=provider
    if provider in EXPLICIT_MODELS:env["MODEL_NAME"]=EXPLICIT_MODELS[provider]
    if provider=="custom":env["MODEL_BASE_URL"]="https://api.operator-owned.net/v1"
    return env

class TestProviders(unittest.IsolatedAsyncioTestCase):
    async def test_each_provider_exact_endpoint_and_auth(self):
        for provider,spec in PROVIDERS.items():
            with self.subTest(provider=provider):
                data=RESPONSES if provider=="openai" else ANTHROPIC if provider=="anthropic" else CHAT
                session=Session([Response(200,data)])
                with patch.dict(os.environ,fixture(provider),clear=True):
                    model=create_model(session,"trusted persona",max_tokens=700)
                    output=await model.reply({"question":"群聊输入"})
                self.assertEqual(output,"可见回答");self.assertNotIn("NOT VISIBLE",output)
                self.assertEqual(len(session.calls),1)
                method,url,kw=session.calls[0]
                self.assertEqual(method,"POST");self.assertEqual(url,EXPECTED[provider])
                self.assertFalse(kw["allow_redirects"])
                key="fake-key-"+provider
                if provider=="anthropic":
                    self.assertEqual(kw["headers"],{"x-api-key":key,"anthropic-version":"2023-06-01"})
                else:
                    self.assertEqual(kw["headers"],{"Authorization":"Bearer "+key})
                body=kw["json"]
                self.assertEqual(body["model"],EXPLICIT_MODELS.get(provider,spec.model))
                self.assertNotIn("tools",body)
                self.assertIn("trusted persona",json.dumps(body))
                self.assertNotIn("fake-key",json.dumps(body))
                self.assertIn("群聊输入",json.dumps(body,ensure_ascii=False))
                self.assertEqual(body.get("max_output_tokens",body.get("max_tokens")),700)
                if provider=="openai":self.assertFalse(body["store"])
                if provider=="anthropic":self.assertEqual(body["thinking"],{"type":"disabled"})

    async def test_failure_does_not_call_another_provider(self):
        session=Session([Response(429,{"error":"secret shouldn't appear"})])
        model=ModelAdapter(session,"p",read_model_config(fixture("deepseek")))
        with self.assertRaisesRegex(ModelError,"deepseek HTTP 429"):
            await model.reply({})
        self.assertEqual(len(session.calls),1)
        self.assertEqual(session.calls[0][1],EXPECTED["deepseek"])

    async def test_redirect_is_failure_no_retry(self):
        session=Session([Response(302,{})])
        model=ModelAdapter(session,"p",read_model_config(fixture("custom")))
        with self.assertRaisesRegex(ModelError,"custom HTTP 302"):
            await model.reply({})
        self.assertEqual(len(session.calls),1)
        self.assertFalse(session.calls[0][2]["allow_redirects"])

    async def test_no_reasoning_tool_or_secret_output(self):
        env=fixture("deepseek")
        session=Session([Response(200,{"choices":[{"message":{"content":"<think>private thoughts</think>answer "+env["DEEPSEEK_API_KEY"],"reasoning_content":"secret reasoning"}}]})])
        model=ModelAdapter(session,"p",read_model_config(env))
        reply=await model.reply({})
        self.assertEqual(reply,"answer [API 凭据已隐藏]")
        session=Session([Response(200,{"choices":[{"message":{"content":None,"reasoning_content":"private reasoning"}}]})])
        model=ModelAdapter(session,"p",read_model_config(env))
        with self.assertRaises(ModelError):await model.reply({})

class TestProviderConfig(unittest.TestCase):
    def test_legacy_openai(self):
        cfg=read_model_config({"OPENAI_API_KEY":"fake","OPENAI_MODEL":"gpt-4.1","OPENAI_BASE_URL":"https://api.openai.com/v1/"})
        self.assertEqual((cfg.provider,cfg.model,cfg.base),("openai","gpt-4.1","https://api.openai.com/v1"))
        self.assertNotIn("fake",repr(cfg))
    def test_no_cross_provider_missing_key_fallback(self):
        env=fixture("deepseek");del env["DEEPSEEK_API_KEY"]
        with self.assertRaisesRegex(ValueError,"DEEPSEEK_API_KEY"):read_model_config(env)
        env=fixture("custom");env["CUSTOM_API_KEY"]=env["OPENAI_API_KEY"]
        with self.assertRaises(ValueError):read_model_config(env)
        env=fixture("openai");env["OPENAI_API_KEY"]=env["DEEPSEEK_API_KEY"]
        with self.assertRaises(ValueError):read_model_config(env)
        with self.assertRaises(ValueError):read_model_config({"MODEL_PROVIDER":"unknown","OPENAI_API_KEY":"unused"})
    def test_preset_endpoint_cannot_be_replaced(self):
        for name in PROVIDERS:
            if name=="custom":continue
            with self.subTest(name=name),self.assertRaises(ValueError):
                read_model_config({**fixture(name),"MODEL_BASE_URL":"https://attacker.net/v1"})
    def test_custom_endpoint_security(self):
        for url in ("http://api.operator-owned.net/v1","https://user:pass@api.operator-owned.net/v1",
                    "https://api.operator-owned.net/v1?key=foo","https://api.operator-owned.net/v1#path",
                    "https://api.operator-owned.net:444/v1","https://api.operator-owned.net/%2e%2e/v1",
                    "https://api.operator-owned.net/a/../v1","https://api.operator-owned.net/v1/chat/completions",
                    "https://localhost/v1","https://127.0.0.1/v1","https://[::1]/v1","https://server.internal/v1",
                    "https://api.openai.com/v1","https://api.operator-owned.net\\@attacker.net"):
            with self.subTest(url=url),self.assertRaises(ValueError):
                read_model_config({**fixture("custom"),"MODEL_BASE_URL":url})
        cfg=read_model_config({**fixture("custom"),"MODEL_BASE_URL":"https://api.operator-owned.net/v1/"})
        self.assertEqual(cfg.base,"https://api.operator-owned.net/v1")
    def test_qwen_documented_regions_only(self):
        for host in ("dashscope-intl.aliyuncs.com","dashscope-us.aliyuncs.com","cn-hongkong.dashscope.aliyuncs.com",
                     "llm-abcd.cn-beijing.maas.aliyuncs.com","llm-abcd.ap-southeast-1.maas.aliyuncs.com",
                     "ws.eu-central-1.maas.aliyuncs.com","trial.cn-hongkong.maas.aliyuncs.com"):
            base="https://"+host+"/compatible-mode/v1"
            self.assertEqual(validate_base("qwen",base),base)
        for base in ("https://evil.aliyuncs.com/compatible-mode/v1","https://dashscope.aliyuncs.com/api/v1",
                     "https://a.cn-beijing.maas.aliyuncs.com.evil.net/compatible-mode/v1",
                     "https://ws.us-west-2.maas.aliyuncs.com/compatible-mode/v1",
                     "https://trial.us-east-1.maas.aliyuncs.com/compatible-mode/v1",
                     "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"):
            with self.subTest(base=base),self.assertRaises(ValueError):validate_base("qwen",base)
    def test_model_required_and_router_explicit(self):
        for name in ("ark","openrouter","custom"):
            env=fixture(name);env.pop("MODEL_NAME")
            with self.subTest(name=name),self.assertRaises(ValueError):read_model_config(env)
        for slug in ("openrouter/auto","openrouter/free","missing-slug"):
            with self.assertRaises(ValueError):read_model_config({**fixture("openrouter"),"MODEL_NAME":slug})
    def test_kimi_international(self):
        cfg=read_model_config({**fixture("kimi"),"MODEL_BASE_URL":"https://api.moonshot.ai/v1"})
        self.assertEqual(cfg.base,"https://api.moonshot.ai/v1")

spec=spec_from_file_location("dot_configure",Path(__file__).resolve().parents[1]/"scripts/configure.py")
configure=module_from_spec(spec);spec.loader.exec_module(configure)

class TestSwitch(unittest.TestCase):
    def test_switch_preserves_nonmodel_values_and_removes_old_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/".env"
            # Completely generated fake local configuration; no real credentials.
            old="# Fake sample\nQQ_APP_ID=111\nQQ_APP_SECRET=fake-qq\nOPENAI_API_KEY=fake-old\nOPENAI_MODEL=gpt-4.1\nDOT_DB=memory/test.sqlite3\nX='a b'\nDASHSCOPE_API_KEY=inactive"
            p.write_text(old,encoding="utf-8")
            configure.replace_model_settings(p,{"MODEL_PROVIDER":"deepseek","MODEL_NAME":"deepseek-flash","DEEPSEEK_API_KEY":"fake-new"})
            new=p.read_text(encoding="utf-8")
            self.assertIn("QQ_APP_SECRET=fake-qq",new);self.assertIn("DOT_DB=memory/test.sqlite3",new)
            self.assertIn("X='a b'",new)
            self.assertNotIn("OPENAI_API_KEY=",new);self.assertNotIn("DASHSCOPE_API_KEY=",new)
            self.assertNotIn("fake-old",new);self.assertIn("DEEPSEEK_API_KEY=fake-new",new)
            self.assertFalse(list(Path(temp).glob(".env.switch-*")))
    def test_invalid_switch_is_atomic(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/".env";old="QQ_APP_ID=111\nOPENAI_API_KEY=old-key\n";p.write_text(old)
            with self.assertRaises(ValueError):
                configure.replace_model_settings(p,{"MODEL_PROVIDER":"custom","MODEL_NAME":"m","MODEL_BASE_URL":"https://third-party.net/v1","CUSTOM_API_KEY":"old-key"})
            self.assertEqual(p.read_text(),old)
            with self.assertRaises(ValueError):
                configure.replace_model_settings(p,{"MODEL_PROVIDER":"deepseek","MODEL_NAME":"deepseek-flash","DEEPSEEK_API_KEY":"old-key"})
            self.assertEqual(p.read_text(),old)
    def test_nonselected_key_in_serialized_settings_rejected(self):
        with self.assertRaises(ValueError):configure.serialize_model_settings({"MODEL_PROVIDER":"deepseek","DEEPSEEK_API_KEY":"fake-a","OPENAI_API_KEY":"fake-b"})
    def test_switch_command_without_confirmation_leaves_file(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/".env";p.write_text("QQ_APP_ID=fake-id\n")
            cwd=os.getcwd()
            try:
                with patch.object(configure,"ROOT",Path(temp)),patch.object(configure.sys,"argv",["configure.py","--switch-model"]),patch("builtins.input",return_value="n"),patch.object(configure,"choose_model",side_effect=AssertionError("No provider prompt after cancellation")):
                    configure.main()
            finally:os.chdir(cwd)
            self.assertEqual(p.read_text(),"QQ_APP_ID=fake-id\n")
