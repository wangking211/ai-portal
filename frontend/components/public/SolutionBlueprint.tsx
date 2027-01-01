/**
 * Generic capability architecture diagram for solution pages.
 * Illustrative only ("方案架构示意，非具体项目交付图"), rendered for the official theme.
 */
type Layer = { label: string; items: string[] };
type Blueprint = { title: string; layers: Layer[] };

const BLUEPRINTS: Record<string, Blueprint> = {
  education: {
    title: "教育机构智能化 · 能力架构示意",
    layers: [
      { label: "业务场景", items: ["招生与咨询", "课程教学", "学习辅导", "测评与改进"] },
      { label: "产品能力", items: ["AICourse", "DeepTutor", "Assessment", "Reading Intelligence", "MindOS"] },
      { label: "知识与数据", items: ["课程内容", "学习过程", "测评结果", "教研资料"] },
      { label: "集成与治理", items: ["统一身份", "权限与数据规范", "系统集成"] },
    ],
  },
  "enterprise-learning": {
    title: "企业学习与人才发展 · 能力架构示意",
    layers: [
      { label: "业务场景", items: ["岗位学习", "培训交付", "测评盘点", "职业发展"] },
      { label: "产品能力", items: ["Assessment", "AITalent", "AICourse", "DeepTutor", "Career Platform"] },
      { label: "知识与数据", items: ["岗位能力模型", "学习记录", "测评结果", "人才档案"] },
      { label: "集成与治理", items: ["权限分级", "数据保护", "系统对接"] },
    ],
  },
  "enterprise-ai": {
    title: "企业 AI 与智能协作 · 能力架构示意",
    layers: [
      { label: "业务场景", items: ["企业知识助手", "任务协同", "流程协作", "设备连接"] },
      { label: "产品能力", items: ["MindOS", "Reading Intelligence", "Content Intelligence", "Device Control"] },
      { label: "知识与数据", items: ["内部知识", "业务系统", "工具与设备", "任务记录"] },
      { label: "集成与治理", items: ["权限边界", "人工审阅", "操作审计"] },
    ],
  },
  "knowledge-intelligence": {
    title: "知识智能与内容生产 · 能力架构示意",
    layers: [
      { label: "业务场景", items: ["企业知识库", "专业研究", "课程内容", "内容生产"] },
      { label: "产品能力", items: ["Reading Intelligence", "Content Intelligence", "MindOS", "DeepTutor"] },
      { label: "知识与数据", items: ["资料库", "知识关联", "内容素材", "审核记录"] },
      { label: "集成与治理", items: ["授权与版权", "人工审核", "更新责任"] },
    ],
  },
  commerce: {
    title: "AI 电商与供应链协同 · 能力架构示意",
    layers: [
      { label: "业务场景", items: ["多店铺运营", "订单履约", "内容生产", "供应链协同"] },
      { label: "产品能力", items: ["ROBOT", "Content Intelligence", "MindOS", "Device Control"] },
      { label: "知识与数据", items: ["商品与店铺", "订单与库存", "内容素材", "履约状态"] },
      { label: "集成与治理", items: ["数据口径", "权限管理", "系统对接"] },
    ],
  },
};

export function SolutionBlueprint({ slug }: { slug: string }) {
  const blueprint = BLUEPRINTS[slug];
  if (!blueprint) return null;
  return (
    <section className="site-section solution-blueprint" aria-label={blueprint.title}>
      <div className="site-wrap">
        <div className="site-section-head">
          <h2>方案架构示意</h2>
        </div>
        <p className="blueprint-note">通用能力架构示意，用于说明业务场景、产品能力、知识与数据以及集成治理之间的关系；非具体项目交付图，实际架构以项目评估与双方约定为准。</p>
        <div className="blueprint-layers">
          {blueprint.layers.map((layer, index) => (
            <div className="blueprint-layer" key={layer.label}>
              <span className="blueprint-step" aria-hidden="true">0{index + 1}</span>
              <h3>{layer.label}</h3>
              <ul>
                {layer.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
