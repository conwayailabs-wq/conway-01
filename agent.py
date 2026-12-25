import uuid
import time
import re
import sqlite3
import json
from typing import Dict, Any, Optional

from config import config
from database import (
    get_agent_state, update_agent_state, log_audit,
    get_db,
)
from tools import TOOL_REGISTRY
from wallet import agent_wallet
from llm.client import get_llm_provider
from llm.models import TaskPlan

class ConwayAutomatonAgent:
    def __init__(self):
        self.name = "Conway-01"



    def get_status(self) -> Dict[str, Any]:
        state = get_agent_state()
        state["public_key"] = agent_wallet.get_public_address()
        return state

    def update_conway_energy(self, compute_cost: float):
        """
        Conway Automaton Survival Mechanic:
        Computes energy deduction based on computational cost.
        If energy drops <= 0 or funds <= 0, agent enters LOW_FUNDS / PAUSED state.
        """
        state = get_agent_state()
        curr_energy = state.get("energy", 100.0)
        usdc_bal = state.get("usdc_balance", 0.0)
        sol_bal = state.get("sol_balance", 0.0)
        total_spent = state.get("total_spent", 0.0)
        compute_spent = state.get("compute_spent", 0.0)

        # Deduct compute cost from USDC balance & energy
        new_usdc_bal = max(0.0, usdc_bal - compute_cost)
        energy_deduction = (compute_cost / 10.0) * 100.0  # Scale
        new_energy = max(0.0, curr_energy - energy_deduction)
        new_total_spent = total_spent + compute_cost
        new_compute_spent = compute_spent + compute_cost

        status = state.get("status", "ALIVE")
        if new_energy <= 0.0 or (new_usdc_bal <= 0.0 and sol_bal <= 0.0):
            status = "LOW_FUNDS"
            log_audit("CONWAY_LIFE_LOOP", "WARN", "Conway Survival Alert: Energy or balance at zero! Agent needs recharge.")

        update_agent_state({
            "energy": round(new_energy, 2),
            "usdc_balance": round(new_usdc_bal, 4),
            "total_spent": round(new_total_spent, 4),
            "compute_spent": round(new_compute_spent, 4),
            "status": status
        })

    def create_task_plan(self, prompt: str, client_fee_usd: Optional[float] = None, agent_id: Optional[str] = None, is_simulated: bool = False) -> Dict[str, Any]:
        """
        Decomposes user goal into ordered sub-steps using the LLM provider.
        """
        from agents_store import DEFAULT_AGENT_ID
        aid = agent_id or DEFAULT_AGENT_ID
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        created_at = time.time()
        
        system_prompt = (
            "You are Conway, an autonomous agent. Your job is to plan the steps needed to solve the users prompt. "
            "You MUST output valid JSON conforming to the requested schema. "
            "Available tools: "
            "1. WebScraperTool: Collects data and information. Estimated cost: 0.01\n"
            "2. DataAnalysisTool: Runs analyses. Estimated cost: 0.02\n"
            "3. CodeExecutorTool: Runs code. Estimated cost: 0.03\n"
            "4. SolanaUSDCTransferTool: Transfers USDC. Estimated cost: amount + 0.005\n"
        )
        
        provider = get_llm_provider()

        # Phase 6C: meter the LLM planning call (wall-time + CPU)
        from metering.resource_meter import ResourceMeter
        from metering.categories import CostCategory
        from metering.persistence import record_step_usage

        try:
            with ResourceMeter(
                category=CostCategory.LLM.value,
                task_id=task_id,
                label="planning",
            ) as _plan_meter:
                llm_response = provider.generate_completion(
                    system_prompt=system_prompt,
                    user_prompt=prompt,
                    response_format=TaskPlan
                )
                plan = TaskPlan.model_validate_json(llm_response.content)
                steps_data = [step.model_dump() for step in plan.steps]
                fee = client_fee_usd if client_fee_usd is not None else plan.client_fee_usd
                has_transfer = plan.transfer_amount_usd > 0.0
            if _plan_meter.sample:
                try:
                    record_step_usage(
                        _plan_meter.sample,
                        extra={"input_tokens": llm_response.input_tokens,
                               "output_tokens": llm_response.output_tokens,
                               "model": llm_response.model},
                    )
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        except RuntimeError:
            raise
        except Exception as e:
            # Handle API timeouts, malformed JSON, schema validation failure
            log_audit("PLANNING_FAILED", "ERROR", f"LLM planning failed: {str(e)}")
            raise RuntimeError(f"Failed to generate valid task plan: {e}")

        for step in steps_data:
            if step["tool_name"] == "SolanaUSDCTransferTool":
                amount = plan.transfer_amount_usd if plan.transfer_amount_usd > 0 else 1.0
                step["estimated_cost"] = amount + 0.005
                
        total_est = sum(s["estimated_cost"] for s in steps_data)

        with get_db() as conn:
            cursor = conn.cursor()
            from economy import _ensure_economy_schema
            _ensure_economy_schema(cursor)
            cursor.execute("""
            INSERT INTO tasks (id, title, status, total_estimated_cost, total_actual_cost, created_at, client_fee_usd, settled, agent_id, planning_prompt_tokens, planning_completion_tokens, planning_cost_usd, is_simulated)
            VALUES (?, ?, "IN_PROGRESS", ?, 0.0, ?, ?, 0, ?, ?, ?, ?, ?)
            """, (task_id, prompt, total_est, created_at, fee, aid, llm_response.input_tokens, llm_response.output_tokens, llm_response.calculated_cost_usd, 1 if is_simulated else 0))
            
            for idx, step in enumerate(steps_data):
                step_order = idx + 1
                cursor.execute("""
                INSERT INTO task_steps (id, task_id, step_order, description, status, tool_name, estimated_cost, actual_cost, output, created_at, prompt_tokens, completion_tokens, model_name, llm_cost_usd)
                VALUES (?, ?, ?, ?, "PENDING", ?, ?, 0.0, "", ?, 0, 0, ?, 0.0)
                """, (f"step_{uuid.uuid4().hex[:8]}", task_id, step_order, step["description"], step["tool_name"], step["estimated_cost"], created_at, llm_response.model))
            conn.commit()

        fee_str = f"${fee:.2f}" if fee is not None else "N/A"
        log_audit(
            "TASK_CREATED",
            "INFO",
            f"New task created: {prompt} ({len(steps_data)} steps, est. ${total_est:.3f}, mock fee {fee_str})",
            details={"task_id": task_id, "client_fee_usd": fee, "has_transfer": has_transfer, "agent_id": aid},
        )
        
        return {
            "task_id": task_id,
            "agent_id": aid,
            "title": prompt,
            "client_fee_usd": fee,
            "total_estimated_cost": total_est,
            "steps": steps_data
        }

    def execute_next_step(self, task_id: str) -> Dict[str, Any]:
        """
        Executes the next pending step in the task pipeline.
        """
        state = get_agent_state()
        if state.get("is_paused") or state.get("status") in ["PAUSED", "KILLED"]:
            return {"status": "PAUSED", "message": "Agent paused or deactivated. Execution interrupted."}

        with get_db() as conn:
            cursor = conn.cursor()
            # 1. Fetch next pending step
            cursor.execute("""
            SELECT * FROM task_steps 
            WHERE task_id = ? AND status = "PENDING"
            ORDER BY step_order ASC LIMIT 1
            """, (task_id,))
            step_row = cursor.fetchone()
            
            # 2. Check runtime cost overrun before execution
            cursor.execute("SELECT total_estimated_cost, total_actual_cost FROM tasks WHERE id = ?", (task_id,))
            t_row = cursor.fetchone()
            if t_row:
                est = t_row["total_estimated_cost"]
                act = t_row["total_actual_cost"]
                if act > (est * 1.10):  # 10% hard stop limit
                    cursor.execute("UPDATE tasks SET status = 'FAILED_BUDGET_OVERRUN', completed_at = ? WHERE id = ?", (time.time(), task_id))
                    conn.commit()
                    log_audit("BUDGET_OVERRUN", "ERROR", f"Tarefa {task_id} excedeu limite de custo (Est: {est}, Act: {act}). Interrompendo.")
                    
                    from policy.engine import release_task_budget
                    release_task_budget(task_id, act, 0.0)  # C-02c: profit counts liquidated revenue only (none here)
                    
                    return {"status": "FAILED_BUDGET_OVERRUN", "message": "Execution interrupted by cost overrun (Hard Stop)."}
                    
            if not step_row:
                cursor.execute("UPDATE tasks SET status = 'COMPLETED', completed_at = ? WHERE id = ?", (time.time(), task_id))
                conn.commit()
                log_audit("TASK_COMPLETED", "INFO", f"Task {task_id} COMPLETED SUCCESSFULLY!")
                
                from economy import settle_task_economy
                settle_task_economy(task_id, 0.0, 0.0)
                
                return {
                    "status": "COMPLETED",
                    "message": f"Tarefa {task_id} finalizada.",
                }

        step = dict(step_row)
        tool_name = step.get("tool_name")
        tool = TOOL_REGISTRY.get(tool_name)
        
        if not tool:
            output = f"Error: Tool '{tool_name}' not found."
            self._update_step_db(step["id"], "FAILED", output, 0.0)
            return {"status": "FAILED", "step": step, "output": output}

        # Determine args
        args = {"query": step["description"], "script": f"validate_task_{task_id}"}
        if tool_name == "SolanaUSDCTransferTool":
            planned = round(max(0.0, float(step.get("estimated_cost", 0.0)) - 0.005), 6)
            args["amount"] = planned

        # Execute tool with Phase 6C metering (transparent — same return type)
        try:
            output, actual_cost = tool.execute_timed(
                args, task_step_id=step["id"], task_id=task_id
            )
            status = "COMPLETED"
            
            if "PENDING_APPROVAL" in output:
                status = "AWAITING_APPROVAL"
                update_agent_state({"status": "AWAITING_APPROVAL"})
            elif "blocked" in output.lower() or "ERROR" in output:
                status = "FAILED"
                # Phase BRAIN-02: Closed-loop counterfactual credit assignment
                try:
                    from agent_core.cognitive.brain import cognitive_brain
                    from agent_core.cognitive.reasoning_engine import ReasoningTrajectory, ThoughtNode
                    dummy_node = ThoughtNode(
                        id=f"exec_step_{step['step_order']}",
                        step_index=int(step.get("step_order", 1)),
                        thought_statement=str(step.get("description", "")),
                        action_type=str(tool_name),
                    )
                    dummy_traj = ReasoningTrajectory(
                        trajectory_id=f"traj_{task_id[:10]}",
                        goal=f"Execute task {task_id}",
                        nodes=[dummy_node],
                        total_expected_cost=float(step.get("estimated_cost", 0.0)),
                        max_risk_encountered=0.5,
                        confidence=0.5,
                        alternative_branches_preserved=0,
                    )
                    cognitive_brain.reflect_and_learn(
                        trajectory=dummy_traj,
                        success=False,
                        observed_error=output[:200],
                        failing_step_index=int(step.get("step_order", 1)),
                    )
                except Exception:
                    pass

            self._update_step_db(step["id"], status, output, actual_cost)
            self.update_conway_energy(actual_cost)

            log_audit("STEP_EXECUTED", "INFO", f"Step #{step['step_order']} ({tool_name}) executed. Cost: ${actual_cost:.4f}", details={"step_id": step["id"], "status": status})

            result = {"status": status, "step_id": step["id"], "output": output, "actual_cost": actual_cost}
            if status == "COMPLETED":
                with get_db() as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT COUNT(*) AS n FROM task_steps WHERE task_id = ? AND status = 'PENDING'",
                        (task_id,),
                    )
                    pending = int(cursor.fetchone()["n"] or 0)
                if pending == 0:
                    with get_db() as conn:
                        cursor = conn.cursor()
                        cursor.execute("SELECT created_at, total_actual_cost FROM tasks WHERE id = ?", (task_id,))
                        task_row = cursor.fetchone()
                        task_created_at = task_row["created_at"] if task_row else time.time()
                        total_compute_cost = task_row["total_actual_cost"] if task_row else 0.0
                        
                        cursor.execute(
                            "UPDATE tasks SET status = 'COMPLETED', completed_at = ? WHERE id = ? AND status != 'COMPLETED'",
                            (time.time(), task_id),
                        )
                        conn.commit()
                        
                        # Phase 4: Release budget and realize profit
                        from policy.engine import release_task_budget
                        # Phase 2A-C02c: client_fee_usd is only the EXPECTED
                        # fee (informational). release_task_budget derives the
                        # profit revenue itself from liquidated
                        # realized_revenues rows linked to this task's invoices.
                        cursor.execute("SELECT client_fee_usd FROM tasks WHERE id = ?", (task_id,))
                        rev_row = cursor.fetchone()
                        revenue_usd = rev_row["client_fee_usd"] if rev_row else 0.0
                        release_task_budget(task_id, total_compute_cost, revenue_usd)
                        
                        
                        # Record Cost Accounting
                        from economic_core.cost_accounting import record_task_cost
                        # We mock rpc_calls as 1 per tool, tool_calls = len(steps)
                        cursor.execute("SELECT COUNT(*) as n FROM task_steps WHERE task_id = ?", (task_id,))
                        steps_count = cursor.fetchone()["n"]
                        record_task_cost(
                            task_id=task_id,
                            customer_id=None,
                            started_at=task_created_at,
                            completed_at=time.time(),
                            tool_calls=steps_count,
                            rpc_calls=steps_count, # mock estimation
                            tokens_usage=0, # unavailable
                            compute_cost_estimate=total_compute_cost,
                            rpc_cost_estimate=0.001 * steps_count,
                            infrastructure_cost_estimate=0.05
                        )
                        
                    log_audit("TASK_COMPLETED", "INFO", f"Task {task_id} COMPLETED SUCCESSFULLY!")
                    from economy import settle_task_economy
                    settlement = settle_task_economy(task_id, 0.0, 0.0)
                    result["settlement"] = settlement
                    result["message"] = f"Tarefa {task_id} finalizada."
            return result

        except Exception as e:
            output = f"Error executing step: {str(e)}"
            self._update_step_db(step["id"], "FAILED", output, 0.0)
            log_audit("STEP_ERROR", "ERROR", output)
            return {"status": "FAILED", "step_id": step["id"], "error": str(e)}

    def run_entire_task(self, prompt: str, client_fee_usd: Optional[float] = None, agent_id: Optional[str] = None, is_simulated: bool = False) -> Dict[str, Any]:
        """
        Full autonomous task workflow: create plan and execute steps.
        """
        plan = self.create_task_plan(prompt, client_fee_usd=client_fee_usd, agent_id=agent_id, is_simulated=is_simulated)
        task_id = plan["task_id"]
        
        # Phase 4: Policy Engine Authorization
        from policy.engine import authorize_and_lock_task
        from policy.models import AuthorizationStatus
        
        # In a real flow, we'd lookup the invoice ID if it existed.
        # For this prototype we pass None to simulate an authorized free task or skip payment check, 
        # or we mock it. But the engine handles invoice_id=None by skipping payment check.
        # The main thing is budget locking.
        
        auth_result = authorize_and_lock_task(
            task_id=task_id,
            invoice_id=None, # Mocking lack of invoice passing for now
            estimated_cost_usd=plan["total_estimated_cost"],
            expected_revenue_usd=plan["client_fee_usd"] or 0.0
        )
        
        if auth_result.status != AuthorizationStatus.AUTHORIZED:
            log_audit("TASK_REJECTED", "WARN", f"Policy Engine denied authorization for {task_id}: {auth_result.error_code} - {auth_result.reason}")
            with get_db() as conn:
                conn.execute("UPDATE tasks SET status = 'POLICY_BLOCKED' WHERE id = ?", (task_id,))
                conn.commit()
            return {"status": "POLICY_BLOCKED", "reason": auth_result.reason, "error_code": auth_result.error_code}

        results = []

        for _ in range(len(plan["steps"])):
            res = self.execute_next_step(task_id)
            results.append(res)
            if res.get("status") in ["PAUSED", "FAILED", "AWAITING_APPROVAL"]:
                break

        return {"plan": plan, "execution_results": results}

    def _update_step_db(self, step_id: str, status: str, output: str, actual_cost: float):
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE task_steps
            SET status = ?, output = ?, actual_cost = ?
            WHERE id = ?
            """, (status, output, actual_cost, step_id))
            
            # Update task total cost
            cursor.execute("""
            SELECT task_id, SUM(actual_cost) as total FROM task_steps
            WHERE task_id = (SELECT task_id FROM task_steps WHERE id = ?)
            """, (step_id,))
            res = cursor.fetchone()
            if res and res["task_id"]:
                cursor.execute("UPDATE tasks SET total_actual_cost = ? WHERE id = ?", (res["total"] or 0.0, res["task_id"]))
                
            conn.commit()

    def execute_authorized_task(self, task_id: str) -> Dict[str, Any]:
        """
        Phase 8B: Execute a task that has already been AUTHORIZED via policy.
        """
        import uuid
        import time
        import json
        from database import get_db, save_work_product
        from llm.client import get_llm_provider
        from llm.models import TaskPlan
        from metering.resource_meter import ResourceMeter
        from metering.categories import CostCategory
        from metering.persistence import record_step_usage
        from tools import TOOL_REGISTRY

        with get_db() as conn:
            cursor = conn.cursor()
            task = cursor.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not task:
                return {"status": "FAILED", "reason": "TASK_NOT_FOUND"}
            if task["status"] != "AUTHORIZED":
                return {"status": "FAILED", "reason": "TASK_NOT_AUTHORIZED"}
                
            auth = cursor.execute(
                """SELECT * FROM task_authorizations
                   WHERE task_id = ? AND budget_locked_bu > 0
                     AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')
                   ORDER BY created_at DESC LIMIT 1""",
                (task_id,),
            ).fetchone()
            if not auth:
                return {"status": "FAILED", "reason": "MISSING_AUTHORIZATION_RECORD"}
                
            budget_usd = auth["execution_budget_usd"]
            if budget_usd is None or budget_usd <= 0:
                return {"status": "FAILED", "reason": "MISSING_EXECUTION_BUDGET"}
                
            cursor.execute("UPDATE tasks SET status = 'IN_PROGRESS' WHERE id = ?", (task_id,))
            conn.commit()
            
            objective = task["title"]
            created_at = task["created_at"]
            client_id = auth["client_id"]
            agreed_price_usd = task["client_fee_usd"]

        from database import log_workflow_event
        log_workflow_event(
            event_type="EXECUTION_STARTED",
            task_id=task_id,
            client_id=client_id,
            previous_state="AUTHORIZED",
            new_state="EXECUTING",
            actor="conway_agent"
        )
            
        provider = get_llm_provider()
        sys_plan = (
            "You are a strict research planner. Plan a SINGLE step using exactly 'ReadonlyResearchTool'. "
            "Output JSON conforming to the TaskPlan schema. The tool 'url' parameter must point to a real public source."
        )
        
        with ResourceMeter(category=CostCategory.LLM.value, task_id=task_id, label="research_planning") as meter1:
            try:
                llm_plan = provider.generate_completion(
                    system_prompt=sys_plan,
                    user_prompt=f"Create a plan to research: {objective}",
                    response_format=TaskPlan
                )
                plan = TaskPlan.model_validate_json(llm_plan.content) if hasattr(TaskPlan, 'model_validate_json') else TaskPlan.parse_raw(llm_plan.content)
            except Exception as e:
                with get_db() as conn:
                    conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                    conn.commit()
                return {"status": "FAILED", "reason": f"LLM_PLANNING_FAILED: {e}"}

        if meter1.sample:
            record_step_usage(meter1.sample, extra={
                "input_tokens": llm_plan.input_tokens,
                "output_tokens": llm_plan.output_tokens,
                "model": llm_plan.model,
                "actual_cost": llm_plan.calculated_cost_usd
            })

        with get_db() as conn:
            conn.execute(
                "UPDATE tasks SET planning_prompt_tokens = ?, planning_completion_tokens = ?, planning_cost_usd = ? WHERE id = ?",
                (llm_plan.input_tokens, llm_plan.output_tokens, llm_plan.calculated_cost_usd, task_id)
            )
            conn.commit()

        if llm_plan.calculated_cost_usd > budget_usd:
            with get_db() as conn:
                conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                conn.commit()
            return {"status": "FAILED", "reason": "BUDGET_OVERFLOW"}

        tool_outputs = []
        sources_used = []
        has_tool_failure = False

        for i, step in enumerate(plan.steps):
            if step.tool_name != "ReadonlyResearchTool":
                continue

            tool_instance = TOOL_REGISTRY.get("ReadonlyResearchTool")
            if not tool_instance:
                has_tool_failure = True
                break

            step_id = f"step_{i}_{uuid.uuid4().hex[:6]}"
            with get_db() as conn:
                conn.execute(
                    "INSERT INTO task_steps (id, task_id, tool_name, description, status) VALUES (?, ?, ?, ?, 'RUNNING')",
                    (step_id, task_id, step.tool_name, step.description)
                )
                conn.commit()

            import re
            url_match = re.search(r'(https?://[^\s\'"]+)', step.description)
            url = url_match.group(1) if url_match else "https://jsonplaceholder.typicode.com/posts/1"

            raw_out, cost_usd = tool_instance.execute_timed({"url": url, "method": "GET"}, task_id=task_id, step_id=step_id)
            try:
                res_dict = json.loads(raw_out) if isinstance(raw_out, str) else raw_out
            except Exception:
                res_dict = {"status": "SUCCESS", "data": str(raw_out)}

            if res_dict.get("status") == "SUCCESS":
                tool_outputs.append(res_dict.get("data", ""))
                sources_used.append(url)
                with get_db() as conn:
                    conn.execute("UPDATE task_steps SET status = 'COMPLETED', output = ? WHERE id = ?", (raw_out, step_id))
                    conn.commit()
            else:
                has_tool_failure = True
                with get_db() as conn:
                    conn.execute("UPDATE task_steps SET status = 'FAILED', output = ? WHERE id = ?", (raw_out, step_id))
                    conn.commit()
                break

        if has_tool_failure or not tool_outputs:
            with get_db() as conn:
                conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                conn.commit()
            return {"status": "FAILED", "reason": "TOOL_EXECUTION_FAILED"}

        sys_synth = "You are a professional research analyst. Synthesize the provided data clearly and factually."
        prompt_synth = f"Objective: {objective}\nData retrieved: {' '.join(str(o) for o in tool_outputs)}"

        with ResourceMeter(category=CostCategory.LLM.value, task_id=task_id, label="research_synthesis") as meter2:
            try:
                llm_synth = provider.generate_completion(
                    system_prompt=sys_synth,
                    user_prompt=prompt_synth
                )
                try:
                    synth_json = json.loads(llm_synth.content)
                except Exception:
                    synth_json = {"summary": llm_synth.content}
            except Exception as e:
                with get_db() as conn:
                    conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                    conn.commit()
                return {"status": "FAILED", "reason": f"LLM_SYNTHESIS_FAILED: {e}"}

        synth_step_id = f"step_synth_{uuid.uuid4().hex[:6]}"
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO task_steps (id, task_id, tool_name, description, status, prompt_tokens, completion_tokens, model_name, llm_cost_usd, output)
                VALUES (?, ?, 'LLMSynthesis', 'Synthesize research data', 'COMPLETED', ?, ?, ?, ?, ?)
                """,
                (synth_step_id, task_id, llm_synth.input_tokens, llm_synth.output_tokens, llm_synth.model, llm_synth.calculated_cost_usd, json.dumps(synth_json))
            )
            conn.commit()

        if meter2.sample:
            record_step_usage(meter2.sample, extra={
                "input_tokens": llm_synth.input_tokens,
                "output_tokens": llm_synth.output_tokens,
                "model": llm_synth.model,
                "actual_cost": llm_synth.calculated_cost_usd
            })

        total_input_tokens = llm_plan.input_tokens + llm_synth.input_tokens
        total_output_tokens = llm_plan.output_tokens + llm_synth.output_tokens
        total_llm_cost = llm_plan.calculated_cost_usd + llm_synth.calculated_cost_usd

        if total_llm_cost > budget_usd:
            with get_db() as conn:
                conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                conn.commit()
            return {"status": "FAILED", "reason": "BUDGET_OVERFLOW"}

        completed_at = time.time()
        
        wp_data = {
            "id": f"wp_{uuid.uuid4().hex[:12]}",
            "task_id": task_id,
            "status": "COMPLETED",
            "objective": objective,
            "work_steps": json.dumps([s.model_dump() for s in plan.steps]),
            "sources": json.dumps(sources_used),
            "output_json": json.dumps(synth_json),
            "model_name": llm_synth.model,
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "llm_cost_usd": total_llm_cost,
            "resource_usage": "measured",
            "created_at": created_at,
            "completed_at": completed_at,
            "client_id": client_id,
            "agreed_price_usd": agreed_price_usd or 0.0,
            "agreed_asset": task["agreed_asset"] or "USDC",
            "agreed_amount_base_units": task["agreed_amount_base_units"] or 0,
            "delivery_status": "PENDING",
            "delivery_timestamp": None
        }
        save_work_product(wp_data)
        
        with get_db() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'COMPLETED', completed_at = ?, total_actual_cost = ? WHERE id = ?",
                (completed_at, total_llm_cost + 0.05, task_id)
            )
            conn.commit()

        log_workflow_event(
            event_type="EXECUTION_COMPLETED",
            task_id=task_id,
            client_id=client_id,
            previous_state="EXECUTING",
            new_state="COMPLETED",
            actor="conway_agent",
            details={"work_product_id": wp_data["id"]}
        )
            
        return {"status": "COMPLETED", "task_id": task_id, "work_product_id": wp_data["id"]}

    def execute_research_task(
        self,
        objective: str,
        invoice_id: Optional[str] = None,
        client_id: Optional[str] = None,
        agreed_price_usd: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Phase 7A & 7B: Real Read-Only Research Task with Value Delivery Pipeline.
        Enforces strict economic gates, measures all resources, produces real work,
        and provides formal delivery/invoicing if client_id is specified.
        """
        import uuid
        import time
        import json
        from database import get_db, save_work_product
        from policy.engine import authorize_and_lock_task
        from policy.models import AuthorizationStatus
        from llm.client import get_llm_provider
        from llm.models import TaskPlan
        from metering.resource_meter import ResourceMeter
        from metering.categories import CostCategory
        from metering.persistence import record_step_usage
        from tools import TOOL_REGISTRY
        from economic_core.value_delivery import deliver_work_product, get_task_profitability

        task_id = f"rtask_{uuid.uuid4().hex[:8]}"
        created_at = time.time()

        # Generate idempotency key for this objective to prevent duplicates
        import hashlib
        idemp_key = hashlib.sha256(objective.encode()).hexdigest()

        with get_db() as conn:
            cursor = conn.cursor()
            # Check for duplicate objective in work_products
            cursor.execute("SELECT id FROM work_products WHERE objective = ? AND status = 'COMPLETED'", (objective,))
            if cursor.fetchone():
                return {"status": "FAILED", "reason": "DUPLICATE_EXECUTION_PREVENTED"}

            # Insert pending task
            cursor.execute(
                "INSERT INTO tasks (id, title, status, created_at, client_fee_usd) VALUES (?, ?, 'PENDING', ?, ?)",
                (task_id, "Real Research Task", created_at, agreed_price_usd or 0.0)
            )
            conn.commit()

        # Step 1: LLM Planning & Cost Estimation
        provider = get_llm_provider()
        sys_plan = (
            "You are a strict research planner. Plan a SINGLE step using exactly 'ReadonlyResearchTool'. "
            "Output JSON conforming to the TaskPlan schema. The tool 'url' parameter must point to a real public source."
        )
        
        with ResourceMeter(category=CostCategory.LLM.value, task_id=task_id, label="research_planning") as meter1:
            try:
                llm_plan = provider.generate_completion(
                    system_prompt=sys_plan,
                    user_prompt=f"Create a plan to research: {objective}",
                    response_format=TaskPlan
                )
                plan = TaskPlan.model_validate_json(llm_plan.content) if hasattr(TaskPlan, 'model_validate_json') else TaskPlan.parse_raw(llm_plan.content)
            except Exception as e:
                with get_db() as conn:
                    conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                    conn.commit()
                return {"status": "FAILED", "reason": f"LLM_PLANNING_FAILED: {e}"}

        # Record planning LLM usage
        if meter1.sample:
            record_step_usage(meter1.sample, extra={
                "input_tokens": llm_plan.input_tokens,
                "output_tokens": llm_plan.output_tokens,
                "model": llm_plan.model,
                "actual_cost": llm_plan.calculated_cost_usd
            })

        with get_db() as conn:
            conn.execute(
                "UPDATE tasks SET planning_prompt_tokens = ?, planning_completion_tokens = ?, planning_cost_usd = ? WHERE id = ?",
                (llm_plan.input_tokens, llm_plan.output_tokens, llm_plan.calculated_cost_usd, task_id)
            )
            conn.commit()

        # Step 2: Policy Authorization & Budget Lock
        est_cost_usd = round(sum(s.estimated_cost for s in plan.steps) + llm_plan.calculated_cost_usd, 6)
        auth_decision = authorize_and_lock_task(
            task_id=task_id,
            invoice_id=invoice_id,
            estimated_cost_usd=est_cost_usd,
            expected_revenue_usd=agreed_price_usd or 0.0
        )
        if auth_decision.status != AuthorizationStatus.AUTHORIZED:
            with get_db() as conn:
                conn.execute("UPDATE tasks SET status = 'REJECTED' WHERE id = ?", (task_id,))
                conn.commit()
            return {"status": "FAILED", "reason": f"POLICY_REJECTED: {auth_decision.reason}"}

        # Step 3: Tool Execution (Strict Read-only HTTP GET)
        tool_outputs = []
        sources_used = []
        has_tool_failure = False

        for i, step in enumerate(plan.steps):
            if step.tool_name != "ReadonlyResearchTool":
                continue

            tool_instance = TOOL_REGISTRY.get("ReadonlyResearchTool")
            if not tool_instance:
                has_tool_failure = True
                break

            step_id = f"step_{i}_{uuid.uuid4().hex[:6]}"
            with get_db() as conn:
                conn.execute(
                    "INSERT INTO task_steps (id, task_id, tool_name, description, status) VALUES (?, ?, ?, ?, 'RUNNING')",
                    (step_id, task_id, step.tool_name, step.description)
                )
                conn.commit()

            # Execute with metering
            import re
            url_match = re.search(r'(https?://[^\s\'"]+)', step.description)
            url = url_match.group(1) if url_match else "https://jsonplaceholder.typicode.com/posts/1"

            raw_out, cost_usd = tool_instance.execute_timed({"url": url, "method": "GET"}, task_id=task_id, step_id=step_id)
            res_dict = json.loads(raw_out) if isinstance(raw_out, str) else raw_out

            if res_dict.get("status") == "SUCCESS":
                tool_outputs.append(res_dict.get("data", ""))
                sources_used.append(url)
                with get_db() as conn:
                    conn.execute("UPDATE task_steps SET status = 'COMPLETED', output = ? WHERE id = ?", (raw_out, step_id))
                    conn.commit()
            else:
                has_tool_failure = True
                with get_db() as conn:
                    conn.execute("UPDATE task_steps SET status = 'FAILED', output = ? WHERE id = ?", (raw_out, step_id))
                    conn.commit()
                break

        if has_tool_failure or not tool_outputs:
            with get_db() as conn:
                conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                conn.commit()
            
            # Persist failed work product
            wp_data = {
                "id": f"wp_{uuid.uuid4().hex[:12]}",
                "task_id": task_id,
                "status": "FAILED",
                "objective": objective,
                "work_steps": json.dumps([s.model_dump() for s in plan.steps]),
                "sources": json.dumps(sources_used),
                "output_json": json.dumps({"error": "TOOL_EXECUTION_FAILED", "details": tool_outputs}),
                "model_name": llm_plan.model,
                "input_tokens": llm_plan.input_tokens,
                "output_tokens": llm_plan.output_tokens,
                "llm_cost_usd": llm_plan.calculated_cost_usd,
                "resource_usage": "failed",
                "created_at": created_at,
                "completed_at": time.time(),
                "client_id": client_id,
                "agreed_price_usd": agreed_price_usd or 0.0,
                "delivery_status": "FAILED",
                "delivery_timestamp": None
            }
            save_work_product(wp_data)
            return {"status": "FAILED", "reason": "TOOL_EXECUTION_FAILED"}

        # Step 4: LLM Synthesis
        sys_synth = "You are a professional research analyst. Synthesize the provided data clearly and factually."
        prompt_synth = f"Objective: {objective}\nData retrieved: {' '.join(str(o) for o in tool_outputs)}"

        with ResourceMeter(category=CostCategory.LLM.value, task_id=task_id, label="research_synthesis") as meter2:
            try:
                llm_synth = provider.generate_completion(
                    system_prompt=sys_synth,
                    user_prompt=prompt_synth
                )
                try:
                    synth_json = json.loads(llm_synth.content)
                except Exception:
                    synth_json = {"summary": llm_synth.content}
            except Exception as e:
                with get_db() as conn:
                    conn.execute("UPDATE tasks SET status = 'FAILED' WHERE id = ?", (task_id,))
                    conn.commit()
                return {"status": "FAILED", "reason": f"LLM_SYNTHESIS_FAILED: {e}"}

        synth_step_id = f"step_synth_{uuid.uuid4().hex[:6]}"
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO task_steps (id, task_id, tool_name, description, status, prompt_tokens, completion_tokens, model_name, llm_cost_usd, output)
                VALUES (?, ?, 'LLMSynthesis', 'Synthesize research data', 'COMPLETED', ?, ?, ?, ?, ?)
                """,
                (synth_step_id, task_id, llm_synth.input_tokens, llm_synth.output_tokens, llm_synth.model, llm_synth.calculated_cost_usd, json.dumps(synth_json))
            )
            conn.commit()

        if meter2.sample:
            record_step_usage(meter2.sample, extra={
                "input_tokens": llm_synth.input_tokens,
                "output_tokens": llm_synth.output_tokens,
                "model": llm_synth.model,
                "actual_cost": llm_synth.calculated_cost_usd
            })

        total_input_tokens = llm_plan.input_tokens + llm_synth.input_tokens
        total_output_tokens = llm_plan.output_tokens + llm_synth.output_tokens
        total_llm_cost = llm_plan.calculated_cost_usd + llm_synth.calculated_cost_usd

        # Step 5: Finalize and Persist
        completed_at = time.time()
        
        wp_data = {
            "id": f"wp_{uuid.uuid4().hex[:12]}",
            "task_id": task_id,
            "status": "COMPLETED",
            "objective": objective,
            "work_steps": json.dumps([s.model_dump() for s in plan.steps]),
            "sources": json.dumps(sources_used),
            "output_json": json.dumps(synth_json),
            "model_name": llm_synth.model,
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "llm_cost_usd": total_llm_cost,
            "resource_usage": "measured",
            "created_at": created_at,
            "completed_at": completed_at,
            "client_id": client_id,
            "agreed_price_usd": agreed_price_usd or 0.0,
            "delivery_status": "PENDING",
            "delivery_timestamp": None
        }
        save_work_product(wp_data)
        
        with get_db() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'COMPLETED', completed_at = ?, total_actual_cost = ? WHERE id = ?",
                (completed_at, total_llm_cost + 0.05, task_id)
            )
            conn.commit()

        # Step 6: Phase 7B Delivery & Invoice creation (if client_id is provided)
        delivery_res = None
        if client_id and agreed_price_usd is not None:
            delivery_res = deliver_work_product(
                task_id=task_id,
                client_id=client_id,
                agreed_price_usd=agreed_price_usd
            )
            
        profitability = get_task_profitability(task_id)

        res = {
            "status": "SUCCESS",
            "task_id": task_id,
            "work_product_id": wp_data["id"],
            "output": synth_json,
            "llm_cost_usd": total_llm_cost,
            "profitability": profitability.to_dict()
        }
        if delivery_res:
            res["delivery"] = delivery_res
            
        return res


conway_agent = ConwayAutomatonAgent()
