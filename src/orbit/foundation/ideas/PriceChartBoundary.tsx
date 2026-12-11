import { Component, type ReactNode } from "react";

type PriceChartBoundaryProps = {
  resetKey: string;
  children: ReactNode;
  onRetry: () => Promise<unknown>;
  recovery: (retry: () => void, retrying: boolean) => ReactNode;
};

type PriceChartBoundaryState = { failed: boolean; retrying: boolean; resetKey: string };

export class PriceChartBoundary extends Component<PriceChartBoundaryProps, PriceChartBoundaryState> {
  state: PriceChartBoundaryState = { failed: false, retrying: false, resetKey: this.props.resetKey };

  static getDerivedStateFromError() { return { failed: true }; }

  static getDerivedStateFromProps({ resetKey }: PriceChartBoundaryProps, state: PriceChartBoundaryState) {
    return resetKey === state.resetKey ? null : { failed: false, retrying: false, resetKey };
  }

  retry = () => {
    if (this.state.retrying) return;
    const { resetKey, onRetry } = this.props;
    this.setState({ retrying: true });
    const end = () => {
      if (this.props.resetKey === resetKey) this.setState({ retrying: false, failed: false });
    };
    void Promise.resolve().then(onRetry).then(end, end);
  };

  render() {
    return this.state.failed ? this.props.recovery(this.retry, this.state.retrying) : this.props.children;
  }
}
